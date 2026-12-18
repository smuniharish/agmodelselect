# Errors and events

## How errors surface

| Situation | Surface |
| --- | --- |
| Invalid request data | Pydantic `ValidationError` when the request is built |
| Registry, lifecycle, health, adapter construction, or candidate-limit failure | `AGModelSelectError`; read `error.info.code` |
| Execution failure | `ModelExecutionResult.error`, an `ErrorInfo`; not raised |
| Stream failure | `AGModelSelectError`, because chunks may already have been produced |
| Transient model failure | The model raises `RetryableModelError` |

## Error codes

| Code | Meaning |
| --- | --- |
| `not_found` | No record has that exact key |
| `duplicate` | A record with that key already exists |
| `conflict` | A concurrent write changed the record first, or a plan target changed after selection |
| `invalid_contract` | The request or binding can't be used this way |
| `invalid_transition` | The lifecycle transition isn't allowed |
| `unavailable` | The target can't run now, for example it has no binding for the requested mode |
| `limit_exceeded` | A configured bound, such as `candidate_limit`, was exceeded |
| `timeout` | The execution or probe budget ran out |
| `busy` | Every worker slot is in use |
| `backend_failure` | A model, store, or evaluator raised an error |
| `invalid_output` | A model or evaluator returned data that breaks its contract |
| `cancelled` | Reported in `execution_failed` events when execution or a stream is cancelled; the cancellation itself propagates |

Error messages are safe to log: they don't include third-party exception
text, credentials, or payloads.

## Events

Pass `RuntimeConfig(event_sink=...)` to receive structured `Event`s. The sink
runs inline, so keep it cheap; its own failures are logged without the
original exception text and never break the operation. Events are also logged
at `DEBUG` on the `agmodelselect` logger.

| Event kind | Emitted when |
| --- | --- |
| `model_registered`, `model_updated`, `model_unregistered` | The registry changes |
| `discovery_completed`, `evaluation_completed`, `selection_completed` | A query finishes |
| `execution_started`, `execution_completed`, `execution_failed` | Execution runs |
| `fallback_planned`, `fallback_used` | A selection plans alternatives, or execution moves to one |
| `health_state_changed` | A transition, update, or probe changes the lifecycle state |

Events carry kinds, identifiers, counts, and error codes, never prompts,
outputs, or credentials. AGModelSelect has no dependency on LangSmith,
Langfuse, or OpenTelemetry; forward events to them from your sink.
