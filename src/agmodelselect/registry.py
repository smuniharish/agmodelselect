"""Concurrency-safe registry with separate process-local execution bindings."""

from collections.abc import Callable
from dataclasses import dataclass
from threading import RLock
from typing import Protocol
from uuid import uuid4

from ._binding import BoundModel, bind
from .contracts import (
    Lifecycle,
    ModelDescriptor,
    ModelGetRequest,
    ModelGetResult,
    ModelKey,
    ModelListRequest,
    ModelListResult,
    ModelRecord,
)
from .discovery import matching
from .errors import AGModelSelectError, ErrorCode, failure
from .operations import (
    ModelLifecycleRequest,
    ModelLifecycleResult,
    ModelRegistrationRequest,
    ModelRegistrationResult,
    ModelUnregistrationRequest,
    ModelUnregistrationResult,
    ModelUpdateRequest,
    ModelUpdateResult,
)
from .persistence import (
    InMemoryMetadataStore,
    MetadataStore,
    StorageSnapshotRequest,
    StorageWriteRequest,
    StoredModel,
)

_HEALTH_STATES = frozenset({Lifecycle.AVAILABLE, Lifecycle.DEGRADED, Lifecycle.UNAVAILABLE})
_BLOCKED = frozenset({Lifecycle.DISABLED, Lifecycle.UNAVAILABLE, Lifecycle.UNREGISTERED})
_TRANSITIONS = {
    Lifecycle.REGISTERED: _HEALTH_STATES | {Lifecycle.VALIDATED, Lifecycle.DISABLED},
    Lifecycle.VALIDATED: _HEALTH_STATES | {Lifecycle.DISABLED},
    Lifecycle.AVAILABLE: _HEALTH_STATES | {Lifecycle.DISABLED},
    Lifecycle.DEGRADED: _HEALTH_STATES | {Lifecycle.DISABLED},
    Lifecycle.UNAVAILABLE: _HEALTH_STATES | {Lifecycle.DISABLED},
    Lifecycle.DISABLED: frozenset({Lifecycle.REGISTERED, Lifecycle.VALIDATED}),
    Lifecycle.UNREGISTERED: frozenset(),
}


@dataclass(frozen=True, slots=True)
class _Entry:
    stored: StoredModel
    binding: BoundModel | None

    @property
    def model(self) -> ModelRecord:
        return self.stored.model

    @property
    def executable(self) -> bool:
        return self.binding is not None and self.binding.executable


class Registry(Protocol):
    """Structural CRUD and lifecycle boundary used by registry clients."""

    def register(self, request: ModelRegistrationRequest, /) -> ModelRegistrationResult:
        """Register a new model key."""

    def update(self, request: ModelUpdateRequest, /) -> ModelUpdateResult:
        """Replace metadata and optionally live references."""

    def unregister(self, request: ModelUnregistrationRequest, /) -> ModelUnregistrationResult:
        """Remove a model."""

    def get(self, request: ModelGetRequest, /) -> ModelGetResult:
        """Retrieve a model."""

    def list(self, request: ModelListRequest, /) -> ModelListResult:
        """List models that match filters."""

    def transition(self, request: ModelLifecycleRequest, /) -> ModelLifecycleResult:
        """Change lifecycle state."""


class ModelRegistry:
    """One runtime's registry; metadata stores can be implemented independently."""

    def __init__(self, store: MetadataStore | None = None) -> None:
        self._store = store if store is not None else InMemoryMetadataStore()
        self._bindings: dict[ModelKey, tuple[str, BoundModel]] = {}
        self._lock = RLock()

    def _entry(self, stored: StoredModel) -> _Entry:
        key = stored.model.descriptor.key
        live = self._bindings.get(key)
        if live is not None:
            if live[0] == stored.revision:
                return _Entry(stored, live[1])
            self._bindings.pop(key)
        return _Entry(stored, None)

    def _lookup(self, key: ModelKey) -> _Entry:
        with self._lock:
            stored = _storage_call(self._store.read, ModelGetRequest(key=key))
            if stored is None:
                self._bindings.pop(key, None)
                raise failure(ErrorCode.NOT_FOUND, "Model key is not registered")
            return self._entry(stored)

    def _snapshot(self) -> tuple[_Entry, ...]:
        with self._lock:
            snapshot = _storage_call(self._store.snapshot, StorageSnapshotRequest())
            if self._bindings:
                keys = {row.model.descriptor.key for row in snapshot}
                for key in self._bindings.keys() - keys:
                    self._bindings.pop(key)
            return tuple(self._entry(item) for item in snapshot)

    def _save(
        self, record: ModelRecord, binding: BoundModel | None, expected: str | None
    ) -> _Entry:
        key = record.descriptor.key
        stored = StoredModel(model=record, revision=uuid4().hex)
        _storage_call(
            self._store.write,
            StorageWriteRequest(key=key, expected_revision=expected, replacement=stored),
        )
        if binding is None:
            self._bindings.pop(key, None)
        else:
            self._bindings[key] = (stored.revision, binding)
        return _Entry(stored, binding)

    def get(self, request: ModelGetRequest) -> ModelGetResult:
        """Retrieve a model by exact key."""
        entry = self._lookup(request.key)
        return ModelGetResult(model=entry.model, execution_attached=entry.executable)

    def list(self, request: ModelListRequest) -> ModelListResult:
        """List matching models sorted by key."""
        rows = matching(self._snapshot(), request.filters)
        return ModelListResult(
            models=tuple(
                entry.model for entry in rows[request.offset : request.offset + request.limit]
            ),
            total=len(rows),
        )

    def register(self, request: ModelRegistrationRequest) -> ModelRegistrationResult:
        """Validate the live contract locally and register a new key."""
        descriptor = _copy_descriptor(request.descriptor)
        binding = bind(descriptor.category, request.model, request.binding)
        record = ModelRecord(
            descriptor=descriptor,
            lifecycle=Lifecycle.VALIDATED
            if binding.executable or binding.stream
            else (Lifecycle.REGISTERED),
        )
        with self._lock:
            if _storage_call(self._store.read, ModelGetRequest(key=descriptor.key)) is not None:
                raise failure(ErrorCode.DUPLICATE, "Model key is already registered")
            entry = self._save(record, binding, None)
        return ModelRegistrationResult(model=entry.model, execution_attached=entry.executable)

    def update(self, request: ModelUpdateRequest) -> ModelUpdateResult:
        """Replace metadata at an existing key without changing its category."""
        descriptor = _copy_descriptor(request.descriptor)
        replace = request.model is not None or request.binding is not None
        replacement = bind(descriptor.category, request.model, request.binding) if replace else None
        with self._lock:
            current = self._lookup(descriptor.key)
            if current.model.descriptor.category != descriptor.category:
                raise failure(
                    ErrorCode.INVALID_CONTRACT, "Model category cannot change at an existing key"
                )
            binding = replacement if replace else (None if request.detach else current.binding)
            state = current.model.lifecycle
            if state != Lifecycle.DISABLED and (replace or request.detach):
                state = (
                    Lifecycle.VALIDATED
                    if binding and (binding.executable or binding.stream)
                    else Lifecycle.REGISTERED
                )
            record = ModelRecord(descriptor=descriptor, lifecycle=state)
            entry = self._save(record, binding, current.stored.revision)
        return ModelUpdateResult(
            model=entry.model,
            execution_attached=entry.executable,
            previous_lifecycle=current.model.lifecycle,
        )

    def unregister(self, request: ModelUnregistrationRequest) -> ModelUnregistrationResult:
        """Remove metadata and release the live binding."""
        with self._lock:
            current = self._lookup(request.key)
            _storage_call(
                self._store.write,
                StorageWriteRequest(key=request.key, expected_revision=current.stored.revision),
            )
            self._bindings.pop(request.key, None)
        return ModelUnregistrationResult(
            model=ModelRecord(descriptor=current.model.descriptor, lifecycle=Lifecycle.UNREGISTERED)
        )

    def transition(self, request: ModelLifecycleRequest) -> ModelLifecycleResult:
        """Apply an allowed lifecycle transition."""
        return self._transition(request)

    def _transition(
        self, request: ModelLifecycleRequest, expected: str | None = None
    ) -> ModelLifecycleResult:
        with self._lock:
            current = self._lookup(request.key)
            if expected is not None and expected != current.stored.revision:
                raise failure(ErrorCode.CONFLICT, "Model changed while the health probe ran")
            state = current.model.lifecycle
            if request.state == state:
                return ModelLifecycleResult(model=current.model, previous=state)
            if request.state not in _TRANSITIONS[state]:
                raise failure(ErrorCode.INVALID_TRANSITION, "Lifecycle transition is not allowed")
            if request.state == Lifecycle.VALIDATED and not (
                current.binding and (current.binding.executable or current.binding.stream)
            ):
                raise failure(ErrorCode.INVALID_TRANSITION, "Validated requires a live contract")
            record = ModelRecord(descriptor=current.model.descriptor, lifecycle=request.state)
            entry = self._save(record, current.binding, current.stored.revision)
        return ModelLifecycleResult(model=entry.model, previous=state)


def _copy_descriptor(descriptor: ModelDescriptor) -> ModelDescriptor:
    # Revalidate nested metadata since caller-owned mappings remain mutable.
    return ModelDescriptor.model_validate(descriptor.model_dump(warnings=False))


def _storage_call[RequestT, ResultT](
    operation: Callable[[RequestT], ResultT], request: RequestT
) -> ResultT:
    try:
        return operation(request)
    except AGModelSelectError as exc:
        raise failure(exc.info.code, f"Metadata store failed: {exc.info.code.value}") from None
    except Exception:
        raise failure(ErrorCode.BACKEND_FAILURE, "Metadata store operation failed") from None
