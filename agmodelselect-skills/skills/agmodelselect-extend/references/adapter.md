# Writing an adapter

An adapter is a function that takes one request object and returns an
`ExecutionBinding`. The runtime handles timeouts, retries, fallback, output
validation, and error sanitizing; the adapter only translates.

## Binding callables

| Field | Signature | Notes |
| --- | --- | --- |
| `executor` | `(input) -> output` | Sync; runs on the 16-slot worker pool from async code |
| `async_executor` | `async (input) -> output` | Preferred by `aexecute`; can be cancelled |
| `streamer` | `async def (input)` that yields chunks | Async generator function; no retries once started |
| `health_check` | `(ModelHealthCheckRequest) -> Lifecycle` | May be async; must not generate |

At least one callable is required. Each must accept one positional
argument, or registration fails with `invalid_contract`. A coroutine
function passed as `executor` is treated as `async_executor`.

The input is the category's typed input: `LanguageInput`,
`EmbeddingInput`, or `RerankingInput`. Return the matching output, an
equivalent mapping, or `ModelOutput(output=..., usage=Usage(...))`.
Preserve `category` for reasoning models. Return exactly one vector per
input text, and reranking indices that are distinct and in range.

## Errors

| Provider failure | Adapter raises | Runtime result |
| --- | --- | --- |
| Rate limit, timeout, 5xx | `RetryableModelError` | Retried if `idempotent=True` and attempts remain, then fallback if authorized |
| Bad request, auth, policy | the original or any exception | `backend_failure`, message sanitized |
| Malformed response | return it as-is | `invalid_output` after validation |

Never put response bodies, prompts, or keys in exception messages that
your own code logs.

## Request object

Follow the built-in adapters: a frozen dataclass or Pydantic model holding
the client and its settings, such as `GatewayAdapterRequest(client, model,
system_prompt)`. Check up front that the client has the methods you call,
and raise `AGModelSelectError(ErrorInfo(code=ErrorCode.INVALID_CONTRACT, ...))`
if it doesn't.

## Optional dependencies

If the adapter imports a framework, import it inside the adapter module
only, declare it as an extra, and keep framework types out of descriptors
and public request contracts.
