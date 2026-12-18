"""Resolve trusted Python objects without running their inference methods."""

import inspect
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass

from .categories import ExecutionInput
from .contracts import Category
from .errors import ErrorCode, failure
from .operations import ExecutionBinding

_METHODS = {
    Category.LANGUAGE: "generate",
    Category.REASONING: "generate",
    Category.EMBEDDING: "embed",
    Category.RERANKING: "rerank",
}


@dataclass(frozen=True, slots=True)
class BoundModel:
    execute: Callable[[ExecutionInput], object] | None
    aexecute: Callable[[ExecutionInput], object] | None
    stream: Callable[[ExecutionInput], AsyncGenerator[object, None]] | None
    health: Callable[..., object] | None

    @property
    def executable(self) -> bool:
        return self.execute is not None or self.aexecute is not None


def _method(model: object, name: str) -> Callable[..., object] | None:
    value = getattr(model, name, None)
    return value if callable(value) else None


def _validate(callback: Callable[..., object]) -> None:
    try:
        signature = inspect.signature(callback)
    except (ValueError, TypeError):
        # Some extension callables do not expose a Python signature.
        return
    try:
        signature.bind(object())
    except TypeError:
        raise failure(
            ErrorCode.INVALID_CONTRACT, "Expected a callable accepting one request"
        ) from None


def bind(category: Category, model: object | None, binding: ExecutionBinding | None) -> BoundModel:
    sync = binding.executor if binding else None
    asynchronous = binding.async_executor if binding else None
    stream = binding.streamer if binding else None
    health = binding.health_check if binding else None
    if model is not None and sync is None and asynchronous is None:
        try:
            native = _method(model, _METHODS[category])
        except Exception:
            raise failure(ErrorCode.INVALID_CONTRACT, "Could not resolve model callable") from None
        if native is not None:
            if inspect.iscoroutinefunction(native):
                asynchronous = native
            else:
                sync = native
        elif stream is None:
            raise failure(
                ErrorCode.INVALID_CONTRACT, "Model does not implement the category contract"
            )
    if sync is not None and inspect.iscoroutinefunction(sync):
        if asynchronous is not None:
            raise failure(ErrorCode.INVALID_CONTRACT, "Multiple asynchronous executors supplied")
        asynchronous, sync = sync, None
    if stream is not None and (
        inspect.isgeneratorfunction(stream) or inspect.iscoroutinefunction(stream)
    ):
        raise failure(ErrorCode.INVALID_CONTRACT, "A streamer must return an async generator")
    for callback in (sync, asynchronous, stream, health):
        if callback is not None:
            _validate(callback)
    return BoundModel(sync, asynchronous, stream, health)
