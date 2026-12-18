# Execution

Execution is a separate, explicit call. Selection never runs a model.

```python
result = runtime.execute(
    ModelExecutionRequest(plan=decision.plan, input=LanguageInput(prompt="Hi"))
)
```

A `ModelExecutionRequest` targets exactly one of `key` (a registered model) or
`plan` (an `ExecutionPlan` from selection).

## Category contracts

| Category | Native method | Input and output |
| --- | --- | --- |
| Language, reasoning | `generate` | `LanguageInput` prompt to `LanguageOutput` text, in the same category |
| Embedding | `embed` | `EmbeddingInput` batch of strings to a same-size batch of equal-width vectors |
| Reranking | `rerank` | `RerankingInput` query and documents to indexed `RankedDocument` scores, with optional `top_k` |

`LanguageModel`, `EmbeddingModel`, and `RerankingModel` are the matching
`Protocol`s. Native methods take their typed input; `async def` methods work
too.

To wrap a model with a different interface, such as one that takes message
lists, give an `ExecutionBinding` callable that converts inputs and outputs.
A callable returns the matching output model, a valid discriminated mapping,
or `ModelOutput` with optional `Usage`. No usage is invented. Batch lengths
and reranking indices are checked, and an invalid output becomes an
`invalid_output` error.

## Sync and async

- `execute(request)` blocks, and prefers a sync binding. Calling it inside a
  running event loop fails with `invalid_contract`; use `aexecute` there.
- `await aexecute(request)` prefers an async binding.

Either can use the other binding mode when needed. Sync callables run on a
bounded, process-local worker pool; if every slot is busy, the attempt fails
with `busy`.

The result holds exactly one of `output` or `error`, plus `usage` when the
model reported it and `metadata` with every attempt and whether a fallback
was used. Execution errors are returned, not raised.

## Streaming

`astream(ModelStreamRequest(key=..., input=...))` consumes an explicitly
attached `ExecutionBinding.streamer` async generator. It yields `ModelOutput`
chunks and validates their categories; batch shape rules apply to complete
outputs only. There is no retry or fallback once a stream has started.

If you may stop early, wrap the stream in `contextlib.aclosing` to guarantee
cleanup:

```python
from contextlib import aclosing

from agmodelselect import LanguageInput, LanguageOutput, ModelExecutionRequest, ModelStreamRequest


async def run_example(runtime, key):
    data = LanguageInput(prompt="Hello")
    result = await runtime.aexecute(ModelExecutionRequest(key=key, input=data))
    if result.error is not None:
        raise RuntimeError(result.error)

    async with aclosing(runtime.astream(ModelStreamRequest(key=key, input=data))) as chunks:
        async for chunk in chunks:
            if isinstance(chunk.output, LanguageOutput):
                print(chunk.output.text)
```

## Retries, fallback, and timeouts

![Execution flow: each planned target is checked for a matching revision, called within the timeout budget, and validated; transient failures retry only when allowed, and fallback moves to the next target only when authorized](../assets/diagrams/execution-flow.png){ .diagram }

`ExecutionOptions` controls the attempt policy:

| Option | Default | Effect |
| --- | --- | --- |
| `timeout` | none | One budget, in seconds, across all attempts and targets |
| `max_attempts` | 1 | Attempts per target, up to 5; only `RetryableModelError` is retried |
| `idempotent` | `False` | Must be `True` for `max_attempts > 1` or `allow_fallback` |
| `allow_fallback` | `False` | Lets a plan move to its alternatives; requires a `plan` |

Without `allow_fallback`, only the primary is attempted. With it, explicit
transient failures (`RetryableModelError`) and unavailable, changed, or busy
targets advance to the next planned alternative. Invalid contracts and
outputs, ordinary backend exceptions, and timeouts are terminal.

Async timeouts and cancellation are cooperative. Running synchronous Python
code can't be stopped by a timeout or cancellation; it keeps its worker slot
until it returns. Set provider-level timeouts and configure SDK-internal
retries separately. External async cancellation propagates as
`CancelledError`.
