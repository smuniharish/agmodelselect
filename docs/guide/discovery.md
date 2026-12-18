# Discovery

```python
result = runtime.discover(ModelDiscoveryRequest(filters=ModelFilter(...)))
```

`list(ModelListRequest(...))` and `discover(ModelDiscoveryRequest(...))` accept
the same `ModelFilter`:

| Filter | Matches when |
| --- | --- |
| `categories` | The model's category is any of these |
| `providers`, `frameworks` | The provider or framework name is any of these |
| `lifecycles` | The lifecycle state is any of these |
| `tags` | The model has all of these tags |
| `capabilities` | The model has every `required` capability |
| `modalities` | The model accepts every requested input and produces every requested output modality |
| `metadata` | Every listed top-level metadata key has exactly this JSON value |

Empty filters don't restrict matches. Requested tags, capabilities, and
modalities are all-of; enumerated sets like provider names are any-of.

Both calls page by ID, then version, and return the `total` count before
pagination (`offset`, and `limit` between 1 and 10,000). Each
`DiscoveryMatch` adds the matched capabilities and whether non-streaming
execution is attached.

## Discovery with constraints

`ModelDiscoveryRequest` also accepts `constraints` (`HardConstraints`) and a
`task` ID. Then discovery returns only models that meet the constraints,
using the evidence stored in their descriptors. It never calls a configured
metric evaluator, so discovery stays a cheap, side-effect-free query.

Discovery is not selection: matching a filter does not make a model eligible.
Use [evaluation](evaluation.md) or [selection](selection.md) for that.
