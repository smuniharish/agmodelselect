# Error handling

Pydantic raises `ValidationError` for invalid input. Registry and selection operations raise
`AGModelSelectError` for errors such as a duplicate key, an unknown exact key, a mismatched benchmark
version, or a candidate or registry limit overflow. Catch it and inspect `error.info.code`. A
custom policy or evidence admission policy returning a non-boolean raises `invalid_output`.

| Code | Raised when |
| --- | --- |
| `not_found` | The exact key is not registered |
| `duplicate` | The key is already registered |
| `invalid_contract` | A benchmark version does not match the key, or a `SelectableLLM` returns no profile or model |
| `limit_exceeded` | Selection exceeds `candidate_limit`, or registration exceeds `max_models` |
| `invalid_output` | A custom or admission policy returned a non-boolean |
| `conflict` | `expected_revision` does not match the current revision |
| `admission_denied` | The evidence admission policy rejected a batch |

Normal ineligibility does not raise an exception. Read each candidate's `checks` and `rejections`;
handle `selected is None` explicitly. Unknown metrics remain unknown, even when the policy permits
selection without them.
