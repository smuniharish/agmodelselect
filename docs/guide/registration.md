# Registration

```python
runtime.register(ModelRegistrationRequest(descriptor=descriptor, model=model))
```

## Keys and versions

A `ModelKey` is an exact `(id, version)` pair. Omitting the version targets an
unversioned record only; there is no implicit latest-version lookup.
Registration rejects a duplicate pair with the `duplicate` error code.

## Descriptors

A `ModelDescriptor` is serializable metadata: key, name, category, and
optionally provider, framework, capabilities, modalities, metadata, resource
requirements, tags, description, and metrics. It never holds a Python model
object, and its metadata rejects common credential field names.

Providers and frameworks are descriptive metadata, not SDK choices.

## Three ways to register

| Register with | Result |
| --- | --- |
| A descriptor only | A catalog entry. It can be discovered, evaluated, and selected, but not executed. |
| A descriptor and a native `model` | The object's `generate`, `embed`, or `rerank` method is attached for its category. |
| A descriptor and an `ExecutionBinding` | Arbitrary trusted callables: `executor`, `async_executor`, `streamer`, and `health_check`. |

Explicit binding callables take precedence over native methods. Registration
checks that each callable exists and, when inspectable, that it accepts one
positional argument. It does not infer return types, contact providers, or run
inference; outputs are checked at execution.

A coroutine function passed as `executor` is used as the async executor. A
`streamer` must be an async generator function.

## Capabilities

Capabilities have normalized, case-insensitive identifiers, optional category
association and modality requirements, descriptions, and JSON metadata.
`StandardCapability` supplies the common identifiers:

| Member | Identifier |
| --- | --- |
| `GENERATE_TEXT` | `text.generate` |
| `REASON` | `text.reason` |
| `EMBED_TEXT` | `text.embed` |
| `RERANK_TEXT` | `text.rerank` |

Other well-formed identifiers work without registering a plugin. Namespace
custom identifiers, for example `acme.tool-calling`, to avoid collisions. A
capability's declared categories and modalities must be consistent with its
model descriptor.

## Evidence

Attach metrics with `EvaluationMetric(metric=..., value=..., source=...)`.

| Metric | Unit and interpretation |
| --- | --- |
| Quality | Comparable normalized value in `[0, 1]`; higher is better |
| Cost | USD for one comparable task invocation; lower is better |
| Latency | Milliseconds for one comparable task invocation; lower is better |
| Memory | Megabytes (decimal MB) for one comparable task invocation; lower is better |

Every metric is `declared`, `estimated`, or `measured`, and can be scoped to a
task ID. Record metrics only from a real source. A metric you don't have is
left out; it is unknown, which is different from zero.

## Updating and unregistering

`update(ModelUpdateRequest(descriptor=...))` replaces the descriptor at the same
key and category. Omit `model` and `binding` to keep the existing attachment,
pass either to replace it, or set `detach=True` to release it. Replacing or
detaching execution resets a non-disabled lifecycle state, so the application
can check health again.

`unregister(ModelUnregistrationRequest(key=...))` removes the model and returns
its final `unregistered` record. In-flight operations keep the binding they
already acquired; the application owns the model's cleanup.
