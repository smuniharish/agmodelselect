# Lifecycle, health, and restarts

## States

| State | Meaning |
| --- | --- |
| `registered` | Metadata only, no live execution contract |
| `validated` | A live execution contract is attached; health not confirmed |
| `available`, `degraded`, `unavailable` | Health set by an operator or probe |
| `disabled` | Excluded from selection and execution |
| `unregistered` | Returned once by `unregister`; the record is gone |

Allowed transitions through
`runtime.transition(ModelLifecycleRequest(key=..., state=...))`:

- `registered` to `validated`, a health state, or `disabled`.
- `validated` and each health state to a health state or `disabled`.
- `disabled` to `registered`, or to `validated` when a live contract is
  attached.

Anything else raises `invalid_transition`. `disabled`, `unavailable`, and
`unregistered` models are never eligible or executable.

## Health probes

`runtime.check_health(ModelHealthCheckRequest(key=..., timeout=5))` and
`acheck_health` call only an explicit `ExecutionBinding(health_check=...)`.
The probe receives the request and returns `Lifecycle.AVAILABLE`,
`DEGRADED`, or `UNAVAILABLE`. Without a probe, or for a disabled model,
`checked` is `False`. A failed probe returns an `error` and leaves the
state unchanged. Nothing runs inference by default; keep probes cheap.

## Updates

`runtime.update(ModelUpdateRequest(descriptor=..., model=... | binding=... | detach=True))`
replaces metadata at the same key and category. Omitting `model` and
`binding` keeps the current binding. Attaching or detaching resets a
non-disabled model to `validated` or `registered`, so health must be
confirmed again. Every update changes the revision and invalidates earlier
plans.

## Restarts and reattachment

Bindings live in process memory only. A durable store restores descriptors
after a restart, but not model objects. Use a built-in one:

```python
from agmodelselect.stores.sqlite import SQLiteMetadataStore, SQLiteStoreConfig

store = SQLiteMetadataStore(SQLiteStoreConfig(path=Path("registry.sqlite3")))
runtime = ModelRuntime(RuntimeConfig(store=store))
```

`agmodelselect.stores.postgres` (extra `postgres`, `PostgresStoreConfig`)
and `agmodelselect.stores.redis` (extra `redis`, `RedisStoreConfig`) work
the same way and are safe to share between processes. For any other
database, use the agmodelselect-extend skill. Close the store, or use it as
a context manager, when the application shuts down.

Reattach each model object explicitly:

```python
stored = runtime.get(ModelGetRequest(key=key))
runtime.update(ModelUpdateRequest(descriptor=stored.model.descriptor, model=load_model(key)))
```

## Cleanup

`runtime.unregister(ModelUnregistrationRequest(key=...))` releases the
binding. In-flight calls keep the binding they already hold. The
application decides when to close provider clients.
