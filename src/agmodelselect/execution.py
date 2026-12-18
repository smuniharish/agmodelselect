"""Execute explicit targets with bounded retry, fallback, and cancellation."""

import asyncio
import inspect
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import aclosing
from time import monotonic

from pydantic import BaseModel, TypeAdapter, ValidationError

from ._binding import BoundModel
from ._workers import run_sync
from .categories import (
    EmbeddingInput,
    EmbeddingOutput,
    ExecutionInput,
    ExecutionOutput,
    RerankingInput,
    RerankingOutput,
)
from .contracts import Category, ExecutionTarget, ModelKey
from .errors import AGModelSelectError, ErrorCode, ErrorInfo, RetryableModelError, failure
from .observability import Event, EventKind, _Events
from .operations import (
    ExecutionAttempt,
    ExecutionMetadata,
    ModelExecutionRequest,
    ModelExecutionResult,
    ModelOutput,
    ModelStreamRequest,
    Usage,
)
from .registry import _BLOCKED, ModelRegistry

_OUTPUT: TypeAdapter[ExecutionOutput] = TypeAdapter(ExecutionOutput)
_USAGE = TypeAdapter(Usage)
_FALLBACK_CODES = frozenset(
    {ErrorCode.NOT_FOUND, ErrorCode.CONFLICT, ErrorCode.UNAVAILABLE, ErrorCode.BUSY}
)


def sync_await[T](callback: Callable[[], Awaitable[T]]) -> T:
    """Run an async callback from synchronous code outside any event loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        pass
    else:
        raise failure(ErrorCode.INVALID_CONTRACT, "Use the async API inside an event loop")

    async def invoke() -> T:
        return await callback()

    return asyncio.run(invoke())


async def invoke_callback(
    callback: Callable[..., object], request: object, *, direct: bool
) -> object:
    """Call a user callback, off-thread unless ``direct``, and await its result."""
    value = callback(request) if direct else await run_sync(callback, request)
    if inspect.isawaitable(value):
        resolved: object = await value
        return resolved
    return value


def _validate_batch(request: ExecutionInput, output: ExecutionOutput) -> None:
    valid = True
    if isinstance(request, EmbeddingInput) and isinstance(output, EmbeddingOutput):
        valid = (
            len(request.texts) == len(output.vectors) and len({len(v) for v in output.vectors}) == 1
        )
    elif isinstance(request, RerankingInput) and isinstance(output, RerankingOutput):
        indices = {item.index for item in output.rankings}
        limit = min(len(request.documents), request.top_k or len(request.documents))
        valid = (
            len(output.rankings) <= limit
            and len(indices) == len(output.rankings)
            and all(index < len(request.documents) for index in indices)
        )
    if not valid:
        raise failure(ErrorCode.INVALID_OUTPUT, "Model output shape does not match its request")


def _normalize(
    raw: object, request: ExecutionInput, *, chunk: bool = False
) -> tuple[ExecutionOutput, Usage | None]:
    usage = None
    try:
        if isinstance(raw, ModelOutput):
            usage = _USAGE.validate_python(raw.usage.model_dump()) if raw.usage else None
            raw = raw.output
        if isinstance(raw, BaseModel):
            raw = raw.model_dump(warnings=False)
        output = _OUTPUT.validate_python(raw)
    except (ValidationError, TypeError, ValueError, AttributeError):
        raise failure(ErrorCode.INVALID_OUTPUT, "Model returned an invalid output") from None
    if output.category != request.category:
        raise failure(ErrorCode.INVALID_OUTPUT, "Model output category does not match input")
    if not chunk:
        _validate_batch(request, output)
    return output, usage


class _Execution:
    def __init__(self, registry: ModelRegistry, events: _Events) -> None:
        self._registry = registry
        self._events = events

    def _binding(
        self,
        key: ModelKey,
        category: Category,
        revision: str | None = None,
        *,
        stream: bool = False,
    ) -> BoundModel:
        entry = self._registry._lookup(key)  # pylint: disable=protected-access
        if revision is not None and revision != entry.stored.revision:
            raise failure(ErrorCode.CONFLICT, "Execution plan target changed; select again")
        if entry.model.descriptor.category != category:
            raise failure(
                ErrorCode.INVALID_CONTRACT, "Execution input does not match model category"
            )
        binding = entry.binding
        if entry.model.lifecycle in _BLOCKED or binding is None:
            raise failure(ErrorCode.UNAVAILABLE, "Model has no available execution binding")
        if not (binding.stream if stream else binding.executable):
            raise failure(ErrorCode.UNAVAILABLE, "Requested execution mode is not attached")
        return binding

    async def execute(
        self, request: ModelExecutionRequest, *, prefer_async: bool
    ) -> ModelExecutionResult:
        request = request.model_copy(deep=True)
        plan = request.plan
        key = plan.primary.key if plan is not None else request.key
        assert key is not None
        targets: tuple[ExecutionTarget | ModelKey, ...] = (
            (plan.primary, *plan.alternatives)
            if plan is not None and request.options.allow_fallback
            else (plan.primary if plan is not None else key,)
        )
        timeout = request.options.timeout
        deadline = monotonic() + timeout if timeout is not None else None
        attempts: list[ExecutionAttempt] = []
        self._events.emit(Event(kind=EventKind.STARTED, key=key))
        try:
            return await self._attempt_targets(request, targets, attempts, deadline, prefer_async)
        except asyncio.CancelledError:
            self._events.emit(Event(kind=EventKind.FAILED, key=key, error=ErrorCode.CANCELLED))
            raise

    async def _attempt_targets(
        self,
        request: ModelExecutionRequest,
        targets: tuple[ExecutionTarget | ModelKey, ...],
        attempts: list[ExecutionAttempt],
        deadline: float | None,
        prefer_async: bool,
    ) -> ModelExecutionResult:
        index = attempt = 0
        while True:
            target = targets[index]
            key = target.key if isinstance(target, ExecutionTarget) else target
            revision = target.revision if isinstance(target, ExecutionTarget) else None
            started = monotonic()
            allowance = deadline - started if deadline is not None else None
            guard = asyncio.timeout(allowance)
            transient = False
            fallback = False
            dispatched = False
            try:
                if allowance is not None and allowance <= 0:
                    raise failure(ErrorCode.TIMEOUT, "Execution deadline exceeded")
                binding = self._binding(key, request.input.category, revision)
                callback = (
                    (binding.aexecute or binding.execute)
                    if prefer_async
                    else (binding.execute or binding.aexecute)
                )
                assert callback is not None
                if index and attempt == 0:
                    self._events.emit(Event(kind=EventKind.FALLBACK_USED, key=key))
                async with guard:
                    dispatched = True
                    raw = await invoke_callback(
                        callback,
                        request.input.model_copy(deep=True),
                        direct=inspect.iscoroutinefunction(callback),
                    )
                    output, usage = _normalize(raw, request.input)
                if guard.expired() or (deadline is not None and monotonic() >= deadline):
                    raise failure(ErrorCode.TIMEOUT, "Execution deadline exceeded")
            except RetryableModelError:
                transient = fallback = True
                error = ErrorInfo(code=ErrorCode.BACKEND_FAILURE, message="Transient model failure")
            except AGModelSelectError as exc:
                code = exc.info.code
                fallback = code == ErrorCode.BUSY or (not dispatched and code in _FALLBACK_CODES)
                error = ErrorInfo(code=code, message=f"Execution failed: {code.value}")
            except TimeoutError:
                code = ErrorCode.TIMEOUT if guard.expired() else ErrorCode.BACKEND_FAILURE
                error = ErrorInfo(code=code, message=f"Execution failed: {code.value}")
            except Exception:  # pylint: disable=broad-exception-caught
                error = ErrorInfo(code=ErrorCode.BACKEND_FAILURE, message="Model execution failed")
            else:
                attempts.append(ExecutionAttempt(key=key, duration_seconds=monotonic() - started))
                self._events.emit(Event(kind=EventKind.COMPLETED, key=key))
                return ModelExecutionResult(
                    key=key,
                    output=output,
                    usage=usage,
                    metadata=ExecutionMetadata(attempts=tuple(attempts), used_fallback=index > 0),
                )
            if guard.expired() or (dispatched and deadline is not None and monotonic() >= deadline):
                transient = fallback = False
                error = ErrorInfo(code=ErrorCode.TIMEOUT, message="Execution deadline exceeded")
            attempts.append(
                ExecutionAttempt(key=key, duration_seconds=monotonic() - started, error=error)
            )
            if transient and attempt + 1 < request.options.max_attempts:
                attempt += 1
            elif fallback and index + 1 < len(targets):
                index, attempt = index + 1, 0
            else:
                self._events.emit(Event(kind=EventKind.FAILED, key=key, error=error.code))
                return ModelExecutionResult(
                    key=key,
                    error=error,
                    metadata=ExecutionMetadata(attempts=tuple(attempts), used_fallback=index > 0),
                )

    async def stream(
        self, request: ModelStreamRequest
    ) -> AsyncGenerator[ModelOutput[ExecutionOutput], None]:
        key = request.key
        deadline = monotonic() + request.timeout if request.timeout is not None else None
        self._events.emit(Event(kind=EventKind.STARTED, key=key))
        try:
            binding = self._binding(key, request.input.category, stream=True)
            assert binding.stream is not None
            source: object = binding.stream(request.input.model_copy(deep=True))
            if not isinstance(source, AsyncGenerator):
                if inspect.iscoroutine(source):
                    source.close()
                raise failure(ErrorCode.INVALID_OUTPUT, "A streamer must return an async generator")
            async with aclosing(source) as stream:
                while True:
                    allowance = deadline - monotonic() if deadline is not None else None
                    if allowance is not None and allowance <= 0:
                        raise failure(ErrorCode.TIMEOUT, "Stream deadline exceeded")
                    guard = asyncio.timeout(allowance)
                    try:
                        async with guard:
                            raw = await anext(stream)
                    except StopAsyncIteration:
                        if guard.expired() or (deadline is not None and monotonic() >= deadline):
                            raise failure(ErrorCode.TIMEOUT, "Stream deadline exceeded") from None
                        break
                    except TimeoutError:
                        if guard.expired():
                            raise failure(ErrorCode.TIMEOUT, "Stream deadline exceeded") from None
                        raise
                    if guard.expired() or (deadline is not None and monotonic() >= deadline):
                        raise failure(ErrorCode.TIMEOUT, "Stream deadline exceeded")
                    output, usage = _normalize(raw, request.input, chunk=True)
                    yield ModelOutput[ExecutionOutput](output=output, usage=usage)
        except (asyncio.CancelledError, GeneratorExit):
            self._events.emit(Event(kind=EventKind.FAILED, key=key, error=ErrorCode.CANCELLED))
            raise
        except AGModelSelectError as exc:
            self._events.emit(Event(kind=EventKind.FAILED, key=key, error=exc.info.code))
            raise failure(exc.info.code, f"Stream failed: {exc.info.code.value}") from None
        except Exception:  # pylint: disable=broad-exception-caught
            self._events.emit(
                Event(kind=EventKind.FAILED, key=key, error=ErrorCode.BACKEND_FAILURE)
            )
            raise failure(ErrorCode.BACKEND_FAILURE, "Model stream failed") from None
        else:
            self._events.emit(Event(kind=EventKind.COMPLETED, key=key))
