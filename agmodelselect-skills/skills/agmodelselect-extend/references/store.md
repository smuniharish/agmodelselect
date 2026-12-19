# Writing a durable metadata store

`ModelRuntime(RuntimeConfig(store=...))` keeps descriptors, lifecycle, and
revisions in a `MetadataStore`. Live model objects and bindings always stay
in process memory.

## Base class

```python
class MetadataStore(ABC):
    @abstractmethod
    def read(self, request: ModelGetRequest, /) -> StoredModel | None: ...
    @abstractmethod
    def snapshot(self, request: StorageSnapshotRequest, /) -> tuple[StoredModel, ...]: ...
    @abstractmethod
    def write(self, request: StorageWriteRequest, /) -> None: ...
    def close(self) -> None: ...  # no-op default; override to release connections
```

- Subclass it; Python refuses to instantiate a subclass that misses a
  method. Every store is a context manager that calls `close()` on exit.
- `StoredModel(model: ModelRecord, revision: str)`.
- `StorageWriteRequest(key, expected_revision, replacement)`. It cannot be
  built with a replacement stored under a different key, so stores never
  check that themselves.

Before writing a store, check the built-in ones in `agmodelselect.stores`:
`sqlite`, `postgres` (extra `postgres`), and `redis` (extra `redis`). Each
passes every promise below.

## Promises (checked by `scripts/check_store.py`)

1. `read` returns `None` for a missing key, and `snapshot` returns `()`
   when the store is empty.
2. A record written with `expected_revision=None` reads back equal.
3. `expected_revision=None` over an existing record raises `conflict`.
4. A stale `expected_revision` raises `conflict` for both replace and
   delete, and changes nothing.
5. A matching revision replaces (`replacement` set) or deletes
   (`replacement=None`).
6. `ModelKey(id="a")` and `ModelKey(id="a", version="2")` are distinct.
7. Returned records are detached: mutating them never changes stored
   data.
8. Concurrent creates of one key have exactly one winner; the rest get
   `conflict`.
9. A second runtime opened on the same storage sees the descriptor with
   `execution_attached=False`, and can reattach with
   `ModelUpdateRequest(model=...)` and then execute.

Raise conflicts with `agmodelselect.persistence.revision_conflict()`.
The registry passes `AGModelSelectError` codes through. Any other exception
becomes `backend_failure` with a generic message.

## Implementation notes

- Serialize with `StoredModel.model_dump_json()` and parse with
  `StoredModel.model_validate_json()`. Parsing yields detached copies for
  free.
- Index by `(id, version)`. SQL primary keys cannot be NULL, so map
  `version=None` to a sentinel like `""`.
- Do compare-and-swap in one atomic step: a transaction with a row lock
  (`BEGIN IMMEDIATE` on SQLite, `SELECT ... FOR UPDATE` on PostgreSQL), a
  conditional `UPDATE ... WHERE revision = ?` with a row-count check, or a
  conditional write (`ConditionExpression` on DynamoDB, a Lua script on
  Redis).
- `snapshot` is called for every list, discovery, and selection. Keep it
  to one query and avoid N+1 reads. Registries that are too large for
  that need filtering upstream, before agmodelselect.
- The application owns connections. Override `close()`; the contract
  calls it on every store it opens.

## Restart and reattachment

```python
runtime = ModelRuntime(RuntimeConfig(store=create_store(path)))
for record in runtime.list(ModelListRequest(limit=1000)).models:
    descriptor = record.descriptor
    runtime.update(ModelUpdateRequest(descriptor=descriptor, model=load(descriptor.key)))
```

Resolve `load` from trusted application code, such as a dictionary of
factories. Never import a module or call a class named in metadata.
