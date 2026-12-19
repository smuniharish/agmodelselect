"""Metadata-only storage boundary. Live objects are never sent to a store."""

from abc import ABC, abstractmethod
from copy import deepcopy
from threading import RLock
from typing import Self

from pydantic import model_validator

from .contracts import Contract, Identifier, ModelGetRequest, ModelKey, ModelRecord
from .errors import AGModelSelectError, ErrorCode, failure


class StoredModel(Contract):
    """Record with the revision used for compare-and-swap writes."""

    model: ModelRecord
    revision: Identifier


class StorageSnapshotRequest(Contract):
    """Request every stored record."""


class StorageWriteRequest(ModelGetRequest):
    """Replace or delete one record when its revision matches.

    ``expected_revision=None`` means the record must not exist yet.
    """

    expected_revision: Identifier | None = None
    replacement: StoredModel | None = None

    @model_validator(mode="after")
    def matching_key(self) -> Self:
        """Reject a replacement stored under a different model key."""
        if self.replacement is not None and self.replacement.model.descriptor.key != self.key:
            raise ValueError("replacement descriptor key must match the written key")
        return self


class MetadataStore(ABC):
    """Base class for stores of detached records with atomic compare-and-swap writes.

    Subclasses implement ``read``, ``snapshot``, and ``write``. Stores that own
    connections override ``close``; every store is a context manager.
    """

    @abstractmethod
    def read(self, request: ModelGetRequest, /) -> StoredModel | None:
        """Return a detached copy of one record, or ``None``."""

    @abstractmethod
    def snapshot(self, request: StorageSnapshotRequest, /) -> tuple[StoredModel, ...]:
        """Return detached copies of every record."""

    @abstractmethod
    def write(self, request: StorageWriteRequest, /) -> None:
        """Atomically replace or delete one record, or raise ``conflict``.

        The write applies only when the stored revision equals
        ``request.expected_revision`` (``None`` when absent).
        """

    def close(self) -> None:
        """Release resources the store owns; the default store owns none."""
        return None

    def __enter__(self) -> Self:
        """Return the store for use in a ``with`` block."""
        return self

    def __exit__(self, *_exc_info: object) -> None:
        """Close the store when the ``with`` block exits."""
        self.close()


def revision_conflict() -> AGModelSelectError:
    """Return the error every store raises when a compare-and-swap fails."""
    return failure(ErrorCode.CONFLICT, "Stored model revision changed")


class InMemoryMetadataStore(MetadataStore):
    """Thread-safe default metadata store."""

    def __init__(self) -> None:
        self._records: dict[ModelKey, StoredModel] = {}
        self._lock = RLock()

    def read(self, request: ModelGetRequest, /) -> StoredModel | None:
        """Return a detached copy of one record, or ``None``."""
        with self._lock:
            item = self._records.get(request.key)
        return _detached(item) if item is not None else None

    def snapshot(self, _request: StorageSnapshotRequest, /) -> tuple[StoredModel, ...]:
        """Return detached copies of every record."""
        with self._lock:
            entries = tuple(self._records.values())
        return tuple(_detached(entry) for entry in entries)

    def write(self, request: StorageWriteRequest, /) -> None:
        """Atomically replace or delete one record, or raise ``conflict``."""
        with self._lock:
            current = self._records.get(request.key)
            if (current.revision if current else None) != request.expected_revision:
                raise revision_conflict()
            if request.replacement is None:
                self._records.pop(request.key, None)
            else:
                self._records[request.key] = _detached(request.replacement)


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
