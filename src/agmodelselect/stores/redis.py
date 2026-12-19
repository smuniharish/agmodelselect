"""Redis metadata store; requires the ``redis`` extra."""

from typing import cast

from pydantic import SecretStr
from redis import Redis

from ..contracts import Contract, Identifier, ModelGetRequest
from ..persistence import (
    MetadataStore,
    StorageSnapshotRequest,
    StorageWriteRequest,
    StoredModel,
    revision_conflict,
)
from ._common import Seconds, key_columns, unreachable

# KEYS: records hash, revisions hash. ARGV: field, expected revision, new revision, body.
# "" means "absent": identifiers are never empty.
_COMPARE_AND_SWAP = """
local current = redis.call('HGET', KEYS[2], ARGV[1]) or ''
if current ~= ARGV[2] then
  return 0
end
if ARGV[3] == '' then
  redis.call('HDEL', KEYS[1], ARGV[1])
  redis.call('HDEL', KEYS[2], ARGV[1])
else
  redis.call('HSET', KEYS[1], ARGV[1], ARGV[4])
  redis.call('HSET', KEYS[2], ARGV[1], ARGV[3])
end
return 1
"""


class RedisStoreConfig(Contract):
    """Redis URL, key namespace, and socket timeout."""

    url: SecretStr
    namespace: Identifier = "agmodelselect"
    timeout: Seconds = 5.0


class RedisMetadataStore(MetadataStore):
    """Metadata store kept in two Redis hashes, shareable across processes.

    Both hashes share a ``{namespace}`` hash tag, so they live in one Redis
    Cluster slot and the compare-and-swap script stays atomic.
    """

    def __init__(self, config: RedisStoreConfig) -> None:
        self._records = f"{{{config.namespace}}}:records"
        self._revisions = f"{{{config.namespace}}}:revisions"
        self._client = Redis.from_url(
            config.url.get_secret_value(),
            decode_responses=True,
            socket_timeout=config.timeout,
            socket_connect_timeout=config.timeout,
        )
        try:
            self._client.ping()
        except Exception:
            self._client.close()
            raise unreachable("Redis") from None
        self._compare_and_swap = self._client.register_script(_COMPARE_AND_SWAP)

    def close(self) -> None:
        """Close the client's connections."""
        self._client.close()

    def read(self, request: ModelGetRequest, /) -> StoredModel | None:
        """Return a detached copy of one record, or ``None``."""
        body = cast("str | None", self._client.hget(self._records, _field(request)))
        return StoredModel.model_validate_json(body) if body is not None else None

    def snapshot(self, _request: StorageSnapshotRequest, /) -> tuple[StoredModel, ...]:
        """Return detached copies of every record, ordered by key."""
        bodies = cast("list[str]", self._client.hvals(self._records))
        rows = (StoredModel.model_validate_json(body) for body in bodies)
        return tuple(sorted(rows, key=lambda row: key_columns(row.model.descriptor.key)))

    def write(self, request: StorageWriteRequest, /) -> None:
        """Atomically replace or delete one record, or raise ``conflict``."""
        replacement = request.replacement
        arguments = (
            _field(request),
            request.expected_revision or "",
            replacement.revision if replacement is not None else "",
            replacement.model_dump_json() if replacement is not None else "",
        )
        if not self._compare_and_swap(keys=(self._records, self._revisions), args=arguments):
            raise revision_conflict()


def _field(request: ModelGetRequest) -> str:
    # Identifiers cannot contain "/", so the field is unambiguous.
    return "/".join(key_columns(request.key))
