# Execution

Execution is a separate, explicit call. It targets one `ModelKey` or one
`ExecutionPlan` from a selection.

## Category contracts

| Category | Native method | Input | Output |
| --- | --- | --- | --- |
| `language`, `reasoning` | `generate` | `LanguageInput(prompt=..., category=...)` | `LanguageOutput(text=..., category=...)` |
| `embedding` | `embed` | `EmbeddingInput(texts=(...))` | `EmbeddingOutput(vectors=(...))`, one equal-width vector per text |
| `reranking` | `rerank` | `RerankingInput(query=..., documents=(...), top_k=None)` | `RerankingOutput(rankings=(RankedDocument(index=..., score=...), ...))` |

A native method may be `def` or `async def`. For any other interface, pass
`ExecutionBinding(executor=..., async_executor=..., streamer=..., health_check=...)`
with at least one callable. A callable receives the typed input and returns
the typed output, an equivalent mapping, or `ModelOutput(output=..., usage=Usage(...))`.
Usage is never invented; leave it out when the provider does not report it.
Explicit binding callables take precedence over native methods.

The output category must match the input, embedding batches must match the
input length, and reranking indices must be distinct and in range.
Otherwise the result has `invalid_output`.

## Sync and async

```python
result = runtime.execute(ModelExecutionRequest(key=key, input=data))
result = await runtime.aexecute(ModelExecutionRequest(key=key, input=data))
```

- `execute` prefers the sync callable. Inside a running event loop it raises
  `AGModelSelectError` with `invalid_contract`.
- `aexecute` prefers the async callable. Sync callables run on a bounded
  pool of 16 workers; when every slot is busy the attempt fails with
  `busy`.
- The result holds exactly one of `output` or `error`, plus
  `metadata.attempts` and `metadata.used_fallback`, and `usage` when
  reported.

## Options

```python
ExecutionOptions(timeout=30, max_attempts=2, idempotent=True, allow_fallback=True)
```

| Field | Rule |
| --- | --- |
| `timeout` | One budget, in seconds, across every attempt and target |
| `max_attempts` | 1 to 5 per target; above 1 requires `idempotent=True` |
| `idempotent` | Declares the request safe to repeat |
| `allow_fallback` | Requires `idempotent=True` and a `plan` |

Only `RetryableModelError` raised by the model is retried. After retries,
`RetryableModelError`, `busy`, and targets that are missing, changed, or
unavailable before dispatch advance to the next planned alternative.
Ordinary exceptions, invalid output, and timeouts are terminal.

Timeouts and cancellation are cooperative. Sync Python code that is already
running cannot be interrupted; it keeps its worker slot until it returns.
Configure provider SDK timeouts and retries separately.

## Streaming

```python
from contextlib import aclosing

request = ModelStreamRequest(key=key, input=LanguageInput(prompt="Hi"), timeout=30)
async with aclosing(runtime.astream(request)) as chunks:
    async for chunk in chunks:
        print(chunk.output.text)
```

Streaming requires an `ExecutionBinding(streamer=...)` async generator. Each
chunk is a `ModelOutput`. There is no retry or fallback once a stream
starts. Failures raise `AGModelSelectError` with a safe message.

## Errors

`result.error.code` is an `ErrorCode`: `not_found`, `conflict`,
`invalid_contract`, `unavailable`, `timeout`, `busy`, `backend_failure`,
`invalid_output`, or `cancelled`. Messages never contain backend exception
text. External cancellation of `aexecute` propagates as
`asyncio.CancelledError`.
