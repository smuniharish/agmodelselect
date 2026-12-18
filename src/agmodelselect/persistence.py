"""Metadata-only storage boundary. Live objects are never sent to a store."""

from copy import deepcopy
from threading import RLock
from typing import Protocol

from .contracts import Contract, Identifier, ModelGetRequest, ModelKey, ModelRecord
from .errors import ErrorCode, failure


class StoredModel(Contract):
    """Record with the revision used for compare-and-swap writes."""

    model: ModelRecord
    revision: Identifier


class StorageSnapshotRequest(Contract):
    """Request every stored record."""


class StorageWriteRequest(ModelGetRequest):
    """Replace or delete one record when its revision matches."""

    expected_revision: Identifier | None = None
    replacement: StoredModel | None = None


class MetadataStore(Protocol):
    """Store detached copies and atomically compare-and-swap by exact model key."""

    def read(self, request: ModelGetRequest, /) -> StoredModel | None:
        """Return a detached copy of one record, or ``None``."""

    def snapshot(self, request: StorageSnapshotRequest, /) -> tuple[StoredModel, ...]:
        """Return detached copies of every record."""

    def write(self, request: StorageWriteRequest, /) -> None:
        """Atomically replace or delete one record, or raise a conflict."""


class InMemoryMetadataStore:
    """Thread-safe default metadata store."""

    def __init__(self) -> None:
        self._records: dict[ModelKey, StoredModel] = {}
        self._lock = RLock()

    def read(self, request: ModelGetRequest) -> StoredModel | None:
        """Return a detached copy of one record, or ``None``."""
        with self._lock:
            item = self._records.get(request.key)
        return _detached(item) if item is not None else None

    def snapshot(self, _request: StorageSnapshotRequest, /) -> tuple[StoredModel, ...]:
        """Return detached copies of every record."""
        with self._lock:
            entries = tuple(self._records.values())
        return tuple(_detached(entry) for entry in entries)

    def write(self, request: StorageWriteRequest) -> None:
        """Atomically replace or delete one record, or raise a conflict."""
        with self._lock:
            current = self._records.get(request.key)
            if (current.revision if current else None) != request.expected_revision:
                raise failure(ErrorCode.CONFLICT, "Stored model revision changed")
            if request.replacement is None:
                self._records.pop(request.key, None)
            elif request.replacement.model.descriptor.key == request.key:
                self._records[request.key] = _detached(request.replacement)
            else:
                raise failure(ErrorCode.INVALID_CONTRACT, "Replacement key does not match")


def _detached(item: StoredModel) -> StoredModel:
    # Only JSON mappings are mutable; the remaining contract tree is frozen.
    desc = item.model.descriptor
    capabilities = tuple(
        cap.model_copy(update={"metadata": deepcopy(cap.metadata)}) for cap in desc.capabilities
    )
    descriptor = desc.model_copy(
        update={
            "metadata": deepcopy(desc.metadata),
            "capabilities": capabilities,
        }
    )
    return item.model_copy(
        update={"model": item.model.model_copy(update={"descriptor": descriptor})}
    )
