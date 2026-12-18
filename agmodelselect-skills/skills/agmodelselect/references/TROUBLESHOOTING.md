# Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `decision.selected is None` | Every model was rejected | Read `decision.rejected[i].rejections`; fix the descriptor or evidence, never loosen a hard limit silently |
| Rejection `unknown_metric` | A hard limit is set but the model has no allowed evidence for it | Add real evidence with its true source, or check `metric_sources`; do not add zero |
| Rejection `health_not_confirmed` | `require_healthy=True` but the state is `validated` or `degraded` | Run a health probe or transition to `available` after a real check |
| Rejection `execution_not_attached` | `require_execution=True` and the model is catalog-only or streaming-only | Attach a model or an `ExecutionBinding(executor=...)` |
| Rejection `missing_capability` | A required capability ID is not declared | Declare the `Capability`; IDs are case-insensitive and lower-cased |
| Rejection `incompatible_modality` | Requested modalities are not in `descriptor.modalities` | Declare the model's real `inputs` and `outputs` |
| Unexpected winner | Different strategy, unknown metrics ranked as `last`, or evidence precedence | Inspect `selected.evaluation.evidence`; task-scoped and `measured` evidence win |
| `decision.plan is None` | The winner has no execution attached | Attach execution or select with `require_execution=True` |
| Validation error: `provide exactly one key or execution plan` | Both or neither of `key` and `plan` | Pass one |
| Validation error: `retries and fallback require explicit idempotency` | `max_attempts > 1` or `allow_fallback=True` without `idempotent=True` | Set it only if the request is safe to repeat |
| `error.code == "conflict"` on a plan | The model was updated after selection | Select again |
| `error.code == "busy"` | All 16 sync worker slots are in use | Use async callables, or lower concurrency |
| `error.code == "invalid_output"` | Wrong output category, batch size, or reranking index | Return the typed output for the input's category |
| `error.code == "backend_failure"` | The model raised; the message is sanitized | Log inside your own binding if you need details |
| `error.code == "timeout"` | The single budget ran out across attempts | Raise `timeout`, or set a provider timeout |
| `AGModelSelectError` `invalid_contract` from `execute` or `check_health` | Called inside a running event loop | Use `await runtime.aexecute(...)` or `acheck_health` |
| `AGModelSelectError` `duplicate` | The exact `(id, version)` is already registered | Use `update`, or a new version |
| `AGModelSelectError` `invalid_transition` | Lifecycle move not allowed, or `validated` without a live contract | See [lifecycle.md](lifecycle.md) |
| `AGModelSelectError` `invalid_contract` on register | The object lacks the category's method, or it takes no positional argument | Implement `generate`, `embed`, or `rerank`, or pass a binding |
| `AGModelSelectError` `limit_exceeded` from `select` | More models than `candidate_limit` | Filter first, or raise the limit deliberately |
| Validation error about credential fields | Metadata contains keys like `api_key` or `password` | Keep credentials in the provider client |
