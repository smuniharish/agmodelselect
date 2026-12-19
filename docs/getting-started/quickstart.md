# Quickstart

Register a profile alongside your existing LLM, state what the task requires, and handle a result
that might have no eligible deployment. The model itself is never inspected or called by the library.

<!-- fmt: off -->
```python
--8<-- "examples/quickstart.py"
```
<!-- fmt: on -->

Run it from the repository with `uv run python examples/quickstart.py`. It prints `reasoner`.
See [registration](../guide/registration.md) for the alternative `SelectableLLM` contract.
