# Persistence and reattachment

The registry keeps two things apart:

1. **Serializable metadata.** `ModelDescriptor`, lifecycle state, and a
   revision, stored as `StoredModel` in a `MetadataStore`.
2. **Live runtime objects.** Model objects and callables, held only in the
   process that attached them.

![Persistence: process A stores only the serializable descriptor and revision; the live binding is never persisted; after a restart, process B reads the stored descriptor and reattaches a new model with update](../assets/diagrams/persistence-reattachment.png){ .diagram }

## Stores

The default `InMemoryMetadataStore` needs no infrastructure. To keep metadata
across restarts, pass your own store:

```python
runtime = ModelRuntime(RuntimeConfig(store=my_store))
```

A `MetadataStore` provides atomic, revision-checked writes and detached reads
and snapshots. It never pickles Python objects. No database backend is built
in; the [`agmodelselect-extend` skill](../agent-skills/agmodelselect-extend.md)
includes a SQLite template and an executable contract with ten promises a
store must keep.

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
