# Error handling

Pydantic raises `ValidationError` for invalid input. Registry and selection operations raise
`AGModelSelectError` for errors such as a duplicate key, an unknown exact key, a mismatched benchmark
version, or a candidate limit overflow. Catch it and inspect `error.info.code`. A custom policy
returning a non-boolean raises `invalid_output`.

Normal ineligibility does not raise an exception. Read each candidate's `checks` and `rejections`;
handle `selected is None` explicitly. Unknown metrics remain unknown, even when the policy permits
selection without them.
