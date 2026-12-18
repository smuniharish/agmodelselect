"""The public facade; each operation receives exactly one request."""

# The facade coordinates internal registry, selection, and execution operations.
# pylint: disable=protected-access

import asyncio
import inspect
from collections.abc import AsyncGenerator
from dataclasses import dataclass

from .categories import ExecutionOutput
from .contracts import (
    DiscoveryMatch,
    Lifecycle,
    ModelDiscoveryRequest,
    ModelDiscoveryResult,
    ModelEvaluationRequest,
    ModelEvaluationResult,
    ModelGetRequest,
    ModelGetResult,
    ModelListRequest,
    ModelListResult,
    ModelRequirements,
    ModelSelectionRequest,
    ModelSelectionResult,
)
from .discovery import capability_ids, matching
from .errors import AGModelSelectError, ErrorCode, ErrorInfo
from .evaluation import MetricEvaluator, evaluate
from .execution import _Execution, invoke_callback, sync_await
from .observability import Event, EventKind, EventSink, _Events
from .operations import (
    ModelExecutionRequest,
    ModelExecutionResult,
    ModelHealthCheckRequest,
    ModelHealthCheckResult,
    ModelLifecycleRequest,
    ModelLifecycleResult,
    ModelOutput,
    ModelRegistrationRequest,
    ModelRegistrationResult,
    ModelStreamRequest,
    ModelUnregistrationRequest,
    ModelUnregistrationResult,
    ModelUpdateRequest,
    ModelUpdateResult,
)
from .persistence import MetadataStore
from .registry import _HEALTH_STATES, ModelRegistry
from .selection import select


@dataclass(frozen=True, slots=True)
class RuntimeConfig:
    """Optional metadata store, metric evaluator, and event sink."""

    store: MetadataStore | None = None
    evaluator: MetricEvaluator | None = None
    event_sink: EventSink | None = None


class ModelRuntime:
    """Register, discover, evaluate, select, and independently execute models."""

    def __init__(self, config: RuntimeConfig | None = None) -> None:
        config = config if config is not None else RuntimeConfig()
        self._registry = ModelRegistry(config.store)
        self._events = _Events(config.event_sink)
        self._execution = _Execution(self._registry, self._events)
        self._evaluator = config.evaluator

    def register(self, request: ModelRegistrationRequest) -> ModelRegistrationResult:
        """Register a model."""
        result = self._registry.register(request)
        self._events.emit(Event(kind=EventKind.REGISTERED, key=result.model.descriptor.key))
        return result

    def get(self, request: ModelGetRequest) -> ModelGetResult:
        """Retrieve a model."""
        return self._registry.get(request)

    def update(self, request: ModelUpdateRequest) -> ModelUpdateResult:
        """Update a model."""
        result = self._registry.update(request)
        self._events.emit(Event(kind=EventKind.UPDATED, key=result.model.descriptor.key))
        self._health_event(
            ModelLifecycleResult(model=result.model, previous=result.previous_lifecycle)
        )
        return result

    def unregister(self, request: ModelUnregistrationRequest) -> ModelUnregistrationResult:
        """Unregister a model."""
        result = self._registry.unregister(request)
        self._events.emit(Event(kind=EventKind.UNREGISTERED, key=request.key))
        return result

    def list(self, request: ModelListRequest) -> ModelListResult:
        """List models."""
        return self._registry.list(request)

    def discover(self, request: ModelDiscoveryRequest) -> ModelDiscoveryResult:
        """Find models matching filters and optional hard constraints."""
        rows = matching(self._registry._snapshot(), request.filters)
        if request.constraints is not None:
            requirements = ModelRequirements(constraints=request.constraints, task=request.task)
            rows = [row for row in rows if evaluate(row, requirements).eligible]
        caps = request.filters.capabilities
        result = ModelDiscoveryResult(
            matches=tuple(
                DiscoveryMatch(
                    model=entry.model,
                    matched_capabilities=(caps.required | caps.optional)
                    & capability_ids(entry.model),
                    execution_attached=entry.executable,
                )
                for entry in rows[request.offset : request.offset + request.limit]
            ),
            total=len(rows),
        )
        self._events.emit(Event(kind=EventKind.DISCOVERED, count=result.total))
        return result

    def evaluate(self, request: ModelEvaluationRequest) -> ModelEvaluationResult:
        """Evaluate one model without executing it."""
        result = evaluate(
            self._registry._lookup(request.key), request.requirements, self._evaluator
        )
        self._events.emit(Event(kind=EventKind.EVALUATED, key=request.key))
        return result

    def select(self, request: ModelSelectionRequest) -> ModelSelectionResult:
        """Rank eligible models and plan fallbacks without executing any."""
        result = select(self._registry._snapshot(), request, self._evaluator)
        key = result.selected.evaluation.model.descriptor.key if result.selected else None
        self._events.emit(Event(kind=EventKind.SELECTED, key=key, count=len(result.alternatives)))
        if result.plan and result.plan.alternatives:
            self._events.emit(
                Event(kind=EventKind.FALLBACK_PLANNED, key=key, count=len(result.plan.alternatives))
            )
        return result

    def execute(self, request: ModelExecutionRequest) -> ModelExecutionResult:
        """Execute synchronously; raises inside a running event loop."""
        return sync_await(lambda: self._execution.execute(request, prefer_async=False))

    async def aexecute(self, request: ModelExecutionRequest) -> ModelExecutionResult:
        """Execute asynchronously, preferring native async callables."""
        return await self._execution.execute(request, prefer_async=True)

    def astream(
        self, request: ModelStreamRequest
    ) -> AsyncGenerator[ModelOutput[ExecutionOutput], None]:
        """Stream outputs from a model with an attached streamer."""
        return self._execution.stream(request)

    def transition(self, request: ModelLifecycleRequest) -> ModelLifecycleResult:
        """Change a model's lifecycle state."""
        result = self._registry.transition(request)
        self._health_event(result)
        return result

    def check_health(self, request: ModelHealthCheckRequest) -> ModelHealthCheckResult:
        """Run the optional health probe synchronously."""
        return sync_await(lambda: self.acheck_health(request))

    async def acheck_health(self, request: ModelHealthCheckRequest) -> ModelHealthCheckResult:
        """Run the optional health probe asynchronously."""
        current = self._registry._lookup(request.key)
        previous = current.model.lifecycle
        callback = current.binding.health if current.binding else None
        if callback is None or previous in (Lifecycle.DISABLED, Lifecycle.UNREGISTERED):
            return ModelHealthCheckResult(model=current.model, previous=previous, checked=False)
        guard = asyncio.timeout(request.timeout)
        try:
            async with guard:
                state = await invoke_callback(
                    callback, request, direct=inspect.iscoroutinefunction(callback)
                )
        except TimeoutError:
            code = ErrorCode.TIMEOUT if guard.expired() else ErrorCode.BACKEND_FAILURE
        except AGModelSelectError as exc:
            code = exc.info.code if exc.info.code == ErrorCode.BUSY else ErrorCode.BACKEND_FAILURE
        except Exception:  # pylint: disable=broad-exception-caught
            code = ErrorCode.BACKEND_FAILURE
        else:
            if guard.expired():
                code = ErrorCode.TIMEOUT
            elif not isinstance(state, Lifecycle) or state not in _HEALTH_STATES:
                code = ErrorCode.INVALID_OUTPUT
            else:
                result = self._registry._transition(
                    ModelLifecycleRequest(key=request.key, state=state), current.stored.revision
                )
                self._health_event(result)
                return ModelHealthCheckResult(model=result.model, previous=previous, checked=True)
        return ModelHealthCheckResult(
            model=current.model,
            previous=previous,
            checked=True,
            error=ErrorInfo(code=code, message=f"Health probe failed: {code.value}"),
        )

    def _health_event(self, result: ModelLifecycleResult) -> None:
        if result.previous != result.model.lifecycle:
            self._events.emit(Event(kind=EventKind.HEALTH_CHANGED, key=result.model.descriptor.key))
