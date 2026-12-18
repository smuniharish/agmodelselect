"""Durable agmodelselect MetadataStore template backed by one SQL table.

Copy this file, rename ``SQLiteMetadataStore``, and port the four SQL
statements to the target database. The invariants are what matter:

- Rows hold ``StoredModel.model_dump_json()``; never pickle or store live
  model objects, clients, or credentials.
- ``write`` is one atomic compare-and-swap on ``revision``. On PostgreSQL use
  ``UPDATE ... WHERE revision = %s`` / ``INSERT ... ON CONFLICT DO NOTHING``
  and check the affected row count, or ``SELECT ... FOR UPDATE`` inside a
  transaction.
- Every read returns freshly parsed objects, so callers cannot mutate
  stored state.

Run ``python scripts/check_store.py store_template:create_store --path assets``
to check a store against the contract.
"""

from __future__ import annotations

import sqlite3
import threading
from typing import TYPE_CHECKING

from agmodelselect import (
    AGModelSelectError,
    ErrorCode,
    ErrorInfo,
    ModelGetRequest,
    ModelKey,
    StorageSnapshotRequest,
    StorageWriteRequest,
    StoredModel,
)

if TYPE_CHECKING:
    from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS agmodelselect_models (
    model_id TEXT NOT NULL,
    model_version TEXT NOT NULL,
    revision TEXT NOT NULL,
    body TEXT NOT NULL,
    PRIMARY KEY (model_id, model_version)
)
"""
# SQL primary keys cannot hold NULL, so an unversioned key is stored as "".
_UNVERSIONED = ""


def _error(code: ErrorCode, message: str) -> AGModelSelectError:
    return AGModelSelectError(ErrorInfo(code=code, message=message))


def _columns(key: ModelKey) -> tuple[str, str]:
    return key.id, key.version if key.version is not None else _UNVERSIONED


class SQLiteMetadataStore:
    """Metadata-only store; one SQLite file shared by every runtime that opens it."""

    def __init__(self, path: Path) -> None:
        self._lock = threading.Lock()
        self._connection = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        with self._lock:
            self._connection.execute(_SCHEMA)

    def close(self) -> None:
        """Close the connection; the application owns the store's lifetime."""
        with self._lock:
            self._connection.close()

    def read(self, request: ModelGetRequest, /) -> StoredModel | None:
        """Return a detached copy of one record, or ``None``."""
        with self._lock:
            row = self._connection.execute(
                "SELECT body FROM agmodelselect_models WHERE model_id = ? AND model_version = ?",
                _columns(request.key),
            ).fetchone()
        return StoredModel.model_validate_json(row[0]) if row else None

    def snapshot(self, request: StorageSnapshotRequest, /) -> tuple[StoredModel, ...]:
        """Return detached copies of every record."""
        del request
        with self._lock:
            rows = self._connection.execute(
                "SELECT body FROM agmodelselect_models ORDER BY model_id, model_version"
            ).fetchall()
        return tuple(StoredModel.model_validate_json(row[0]) for row in rows)

    def write(self, request: StorageWriteRequest, /) -> None:
        """Atomically replace or delete one record, or raise ``conflict``."""
        replacement = request.replacement
        if replacement is not None and replacement.model.descriptor.key != request.key:
            raise _error(ErrorCode.INVALID_CONTRACT, "Replacement key does not match")
        key = _columns(request.key)
        with self._lock:
            # BEGIN IMMEDIATE takes the write lock, so other processes cannot interleave.
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                row = self._connection.execute(
                    "SELECT revision FROM agmodelselect_models "
                    "WHERE model_id = ? AND model_version = ?",
                    key,
                ).fetchone()
                if (row[0] if row else None) != request.expected_revision:
                    raise _error(ErrorCode.CONFLICT, "Stored model revision changed")
                if replacement is None:
                    self._connection.execute(
                        "DELETE FROM agmodelselect_models WHERE model_id = ? AND model_version = ?",
                        key,
                    )
                else:
                    self._connection.execute(
                        "INSERT INTO agmodelselect_models "
                        "(model_id, model_version, revision, body) VALUES (?, ?, ?, ?) "
                        "ON CONFLICT (model_id, model_version) "
                        "DO UPDATE SET revision = excluded.revision, body = excluded.body",
                        (*key, replacement.revision, replacement.model_dump_json()),
                    )
            except BaseException:
                self._connection.execute("ROLLBACK")
                raise
            self._connection.execute("COMMIT")


def create_store(location: Path) -> SQLiteMetadataStore:
    """Factory used by the contract check: open the store kept under ``location``."""
    return SQLiteMetadataStore(location / "agmodelselect.sqlite3")
