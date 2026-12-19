# Persistence and reattachment

The registry keeps two things apart:

1. **Serializable metadata.** `ModelDescriptor`, lifecycle state, and a
   revision, stored as `StoredModel` in a `MetadataStore`.
2. **Live runtime objects.** Model objects and callables, held only in the
   process that attached them.

![Persistence: process A stores only the serializable descriptor and revision; the live binding is never persisted; after a restart, process B reads the stored descriptor and reattaches a new model with update](../assets/diagrams/persistence-reattachment.png){ .diagram }

## Stores

The default `InMemoryMetadataStore` needs no infrastructure and keeps
metadata for the life of the process. To keep metadata across restarts, or
to share one registry between processes, use a built-in durable store:

| Store | Module | Install | Fits |
| --- | --- | --- | --- |
| `SQLiteMetadataStore` | `agmodelselect.stores.sqlite` | nothing extra | one machine, a file next to the application |
| `PostgresMetadataStore` | `agmodelselect.stores.postgres` | `agmodelselect[postgres]` | services already running PostgreSQL |
| `RedisMetadataStore` | `agmodelselect.stores.redis` | `agmodelselect[redis]` | services already running Redis |

Each store takes one config object and is a context manager that releases
its connections:

=== "SQLite"

    ```python
    from pathlib import Path

    from agmodelselect.stores.sqlite import SQLiteMetadataStore, SQLiteStoreConfig

    with SQLiteMetadataStore(SQLiteStoreConfig(path=Path("registry.sqlite3"))) as store:
        runtime = ModelRuntime(RuntimeConfig(store=store))
    ```

=== "PostgreSQL"

    ```python
    import os

    from pydantic import SecretStr

    from agmodelselect.stores.postgres import PostgresMetadataStore, PostgresStoreConfig

    config = PostgresStoreConfig(conninfo=SecretStr(os.environ["REGISTRY_DSN"]))
    with PostgresMetadataStore(config) as store:
        runtime = ModelRuntime(RuntimeConfig(store=store))
    ```

=== "Redis"

    ```python
    import os

    from pydantic import SecretStr

    from agmodelselect.stores.redis import RedisMetadataStore, RedisStoreConfig

    config = RedisStoreConfig(url=SecretStr(os.environ["REGISTRY_REDIS_URL"]))
    with RedisMetadataStore(config) as store:
        runtime = ModelRuntime(RuntimeConfig(store=store))
    ```

Every store writes with an atomic compare-and-swap on the record's revision,
so two processes that update the same model never silently overwrite each
other: the second one gets a `conflict` error and retries from a fresh read.

| Store | How a write stays atomic |
| --- | --- |
| SQLite | `BEGIN IMMEDIATE` takes the file's write lock, then the revision is compared |
| PostgreSQL | One conditional `INSERT`, `UPDATE`, or `DELETE`, checked by its affected-row count |
| Redis | One Lua script compares and writes both hashes on the server |

Stores hold `StoredModel` JSON only. They never pickle Python objects, and
connection strings are `SecretStr`, so they never appear in reprs, logs, or
errors. A store that can't connect raises `backend_failure` without the
connection details.

The table name (SQL) or key namespace (Redis) is configurable, so several
registries can share one database.

For another database, subclass `MetadataStore`. Python refuses to create a
subclass that misses `read`, `snapshot`, or `write`. The
[`agmodelselect-extend` skill](../agent-skills/agmodelselect-extend.md)
includes an executable contract with the nine promises every built-in store
keeps.

## After a restart

A new runtime on the same store sees every record, but with no execution
attached. AGModelSelect never imports or reconstructs code from metadata.
Reattach each model explicitly:

```python
runtime.update(ModelUpdateRequest(descriptor=stored_descriptor, model=new_client))
```

Reattaching resets a non-disabled lifecycle state, so the application checks
health again before relying on the model.

No distributed runtime ownership is built in: each process owns its own
bindings.
