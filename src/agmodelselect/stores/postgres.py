"""PostgreSQL metadata store; requires the ``postgres`` extra."""

from psycopg import sql
from psycopg_pool import ConnectionPool
from pydantic import Field, SecretStr

from ..contracts import Contract, ModelGetRequest
from ..persistence import (
    MetadataStore,
    StorageSnapshotRequest,
    StorageWriteRequest,
    StoredModel,
    revision_conflict,
)
from ._common import DEFAULT_TABLE, Seconds, TableName, key_columns, unreachable

_KEY = sql.SQL("model_id = %s AND model_version = %s")


class PostgresStoreConfig(Contract):
    """Connection string, table name, pool size, and connection timeout."""

    conninfo: SecretStr
    table: TableName = DEFAULT_TABLE
    max_connections: int = Field(default=4, ge=1, le=64)
    timeout: Seconds = 10.0


class PostgresMetadataStore(MetadataStore):
    """Metadata store kept in one PostgreSQL table, shareable across processes."""

    def __init__(self, config: PostgresStoreConfig) -> None:
        table = sql.Identifier(config.table)
        self._read = sql.SQL("SELECT body::text FROM {} WHERE {}").format(table, _KEY)
        self._snapshot = sql.SQL(
            "SELECT body::text FROM {} ORDER BY model_id, model_version"
        ).format(table)
        self._exists = sql.SQL("SELECT 1 FROM {} WHERE {}").format(table, _KEY)
        self._insert = sql.SQL(
            "INSERT INTO {} (model_id, model_version, revision, body) "
            "VALUES (%s, %s, %s, %s::jsonb) ON CONFLICT DO NOTHING"
        ).format(table)
        self._update = sql.SQL(
            "UPDATE {} SET revision = %s, body = %s::jsonb WHERE {} AND revision = %s"
        ).format(table, _KEY)
        self._delete = sql.SQL("DELETE FROM {} WHERE {} AND revision = %s").format(table, _KEY)
        schema = sql.SQL(
            "CREATE TABLE IF NOT EXISTS {} (model_id text NOT NULL, model_version text NOT NULL, "
            "revision text NOT NULL, body jsonb NOT NULL, PRIMARY KEY (model_id, model_version))"
        ).format(table)
        self._pool = ConnectionPool(
            config.conninfo.get_secret_value(),
            min_size=1,
            max_size=config.max_connections,
            timeout=config.timeout,
            kwargs={"autocommit": True},
            open=False,
        )
        try:
            self._pool.open(wait=True, timeout=config.timeout)
            with self._pool.connection() as connection, connection.transaction():
                # Serializes concurrent first starts; CREATE IF NOT EXISTS alone can race.
                connection.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (config.table,))
                connection.execute(schema)
        except Exception:
            self._pool.close()
            raise unreachable("PostgreSQL") from None

    def close(self) -> None:
        """Close every pooled connection."""
        self._pool.close()

    def read(self, request: ModelGetRequest, /) -> StoredModel | None:
        """Return a detached copy of one record, or ``None``."""
        with self._pool.connection() as connection:
            row = connection.execute(self._read, key_columns(request.key)).fetchone()
        return StoredModel.model_validate_json(row[0]) if row else None

    def snapshot(self, _request: StorageSnapshotRequest, /) -> tuple[StoredModel, ...]:
        """Return detached copies of every record, ordered by key."""
        with self._pool.connection() as connection:
            rows = connection.execute(self._snapshot).fetchall()
        return tuple(StoredModel.model_validate_json(row[0]) for row in rows)

    def write(self, request: StorageWriteRequest, /) -> None:
        """Atomically replace or delete one record, or raise ``conflict``.

        Each branch is one conditional statement; an affected-row count other
        than one means the revision did not match.
        """
        key = key_columns(request.key)
        expected = request.expected_revision
        replacement = request.replacement
        with self._pool.connection() as connection:
            if replacement is None and expected is None:
                if connection.execute(self._exists, key).fetchone():
                    raise revision_conflict()
                return
            if replacement is None:
                cursor = connection.execute(self._delete, (*key, expected))
            elif expected is None:
                body = replacement.model_dump_json()
                cursor = connection.execute(self._insert, (*key, replacement.revision, body))
            else:
                body = replacement.model_dump_json()
                cursor = connection.execute(
                    self._update, (replacement.revision, body, *key, expected)
                )
            if cursor.rowcount != 1:
                raise revision_conflict()
