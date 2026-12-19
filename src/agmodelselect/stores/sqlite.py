"""SQLite metadata store; uses only the standard library."""

import sqlite3
import threading
from pathlib import Path

from ..contracts import Contract, ModelGetRequest
from ..persistence import (
    MetadataStore,
    StorageSnapshotRequest,
    StorageWriteRequest,
    StoredModel,
    revision_conflict,
)
from ._common import DEFAULT_TABLE, Seconds, TableName, key_columns


class SQLiteStoreConfig(Contract):
    """Database file, table name, and how long a write waits for the file lock."""

    path: Path
    table: TableName = DEFAULT_TABLE
    timeout: Seconds = 5.0


class SQLiteMetadataStore(MetadataStore):
    """Metadata store kept in one SQLite file, shareable across processes."""

    def __init__(self, config: SQLiteStoreConfig) -> None:
        table = config.table
        self._read = f"SELECT body FROM {table} WHERE model_id = ? AND model_version = ?"
        self._snapshot = f"SELECT body FROM {table} ORDER BY model_id, model_version"
        self._revision = f"SELECT revision FROM {table} WHERE model_id = ? AND model_version = ?"
        self._delete = f"DELETE FROM {table} WHERE model_id = ? AND model_version = ?"
        self._upsert = (
            f"INSERT INTO {table} (model_id, model_version, revision, body) "
            "VALUES (?, ?, ?, ?) ON CONFLICT (model_id, model_version) "
            "DO UPDATE SET revision = excluded.revision, body = excluded.body"
        )
        self._lock = threading.Lock()
        self._connection = sqlite3.connect(
            config.path, timeout=config.timeout, check_same_thread=False, isolation_level=None
        )
        try:
            self._connection.execute(
                f"CREATE TABLE IF NOT EXISTS {table} ("
                "model_id TEXT NOT NULL, model_version TEXT NOT NULL, "
                "revision TEXT NOT NULL, body TEXT NOT NULL, "
                "PRIMARY KEY (model_id, model_version))"
            )
        except BaseException:
            self._connection.close()
            raise

    def close(self) -> None:
        """Close the database connection."""
        with self._lock:
            self._connection.close()

    def read(self, request: ModelGetRequest, /) -> StoredModel | None:
        """Return a detached copy of one record, or ``None``."""
        with self._lock:
            row = self._connection.execute(self._read, key_columns(request.key)).fetchone()
        return StoredModel.model_validate_json(row[0]) if row else None

    def snapshot(self, _request: StorageSnapshotRequest, /) -> tuple[StoredModel, ...]:
        """Return detached copies of every record, ordered by key."""
        with self._lock:
            rows = self._connection.execute(self._snapshot).fetchall()
        return tuple(StoredModel.model_validate_json(row[0]) for row in rows)

    def write(self, request: StorageWriteRequest, /) -> None:
        """Atomically replace or delete one record, or raise ``conflict``."""
        key = key_columns(request.key)
        replacement = request.replacement
        with self._lock:
            # BEGIN IMMEDIATE takes the file's write lock, so other processes cannot interleave.
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                row = self._connection.execute(self._revision, key).fetchone()
                if (row[0] if row else None) != request.expected_revision:
                    raise revision_conflict()
                if replacement is None:
                    self._connection.execute(self._delete, key)
                else:
                    body = replacement.model_dump_json()
                    self._connection.execute(self._upsert, (*key, replacement.revision, body))
            except BaseException:
                self._connection.execute("ROLLBACK")
                raise
            self._connection.execute("COMMIT")
