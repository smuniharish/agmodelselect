# Quickstart

This example registers two deployments the application already owns, asks for the one that can
review a long contract, and prints why the other was rejected. No provider is called; the
objects stand in for your LangChain, Agno, CrewAI, SDK, or custom models.

<!-- fmt: off -->
```python
--8<-- "examples/quickstart.py"
```
<!-- fmt: on -->

Output:

```text
selected: reasoner
rejected: fast ['missing_capability', 'metric_limit']
```

## Step by step

1. **Register.** Each `ModelRegistrationRequest` pairs an `LLMProfile` (plain, serializable facts
   about the deployment) with the live object. The object is stored as an opaque reference; it is
   never inspected, copied, or called.
2. **Describe the task.** `LLMRequirements` says the task needs the `reasoning` capability and
   about 20,000 input plus 1,000 output tokens.
3. **Select.** Every deployment is checked against the requirements before any ranking. `fast`
   lacks `reasoning` (`missing_capability`), and 21,000 tokens exceed its 8,000-token context
   window (`metric_limit`), so it is rejected with both reasons. `reasoner` is the only eligible
   deployment.
4. **Use the result.** `decision.selected.model` is the very object you registered; call it the
   way you already do. If nothing qualifies, `decision.selected` is `None`, so handle that case.

Run it from a clone of the repository with `uv run python examples/quickstart.py`.

## Next steps

- [Registration](../guide/registration.md): profile fields, `SelectableLLM`, and updates.
- [Evaluation](../guide/evaluation.md): context, generation settings, concurrency, and cost.
- [Selection](../guide/selection.md): governance constraints and ranking strategies.
- [Outcome feedback](../guide/feedback.md): rank by how earlier executions went.
