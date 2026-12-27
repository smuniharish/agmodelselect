# Error handling

Pydantic raises `ValidationError` for invalid input, including a profile benchmark whose
`model_version` differs from the profile `version`. Registry, selection, and feedback operations
raise `AGModelSelectError`. Catch it and inspect `error.info.code`; the message is fixed and
never contains input values or third-party exception text.

| Code | Raised when |
| --- | --- |
| `not_found` | The exact key is not registered, or `retract_outcome` names no outcome record |
| `duplicate` | The key is already registered |
| `invalid_contract` | Recorded benchmark evidence names a `model_version` other than the key's; a `SelectableLLM` returns a non-`LLMProfile` profile or no model; or a supplied `FeedbackManager` does not register `FEEDBACK_TYPES` |
| `limit_exceeded` | Selection exceeds `candidate_limit`, registration exceeds `max_models`, or `load_history` would read more than `max_records` records |
| `invalid_output` | A custom or admission policy returned a non-boolean |
| `conflict` | `expected_revision` does not match the current revision; a feedback record is already closed; or an idempotency key is reused for a different report, decision, or record type |
| `admission_denied` | The evidence admission policy rejected a batch |
| `feedback_unavailable` | The Feedback Manager store failed, or returned records outside the manager's tenant or more records than requested; it is never reported as empty history or a recorded outcome |
| `feedback_rejected` | Feedback Manager rejected the record, for example a redaction policy changed a protected field, or the store returned a record that does not match what was submitted |

Normal ineligibility does not raise an exception. Read each candidate's `checks` and `rejections`;
handle `selected is None` explicitly. Unknown metrics remain unknown, even when the policy permits
selection without them.
