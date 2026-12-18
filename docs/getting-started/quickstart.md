# Quickstart

This walk-through registers three language models, selects the best one that
stays under a cost limit, and executes the decision. The complete file is
[`examples/quickstart.py`](https://github.com/smuniharish/agmodelselect/blob/main/examples/quickstart.py)
and runs with only the core package:

```bash
uv run python examples/quickstart.py
```

<!-- fmt: off -->
```python
--8<-- "examples/quickstart.py"
```
<!-- fmt: on -->

```text title="Output"
selected: small
rejected: large (metric_limit)
rejected: mystery (unknown_metric)
output: [small] Hello
```

## What happened

![Sequence: the application registers, discovers, evaluates, and selects; inspects the decision; then sends an explicit execution request that calls the model](../assets/diagrams/decision-flow.png){ .diagram }

1. **Registration.** Each `ModelDescriptor` names the category, a standard
   capability, and metrics labelled with their source. `EchoModel` has a
   `generate` method, so it is attached as a native language model.
2. **Hard constraints.** `max_cost=0.002` rejected `large` (`metric_limit`).
   `mystery` has no cost evidence, so the limit can't be proven and it is
   rejected as `unknown_metric`. A higher quality claim cannot buy past a
   hard limit.
3. **Ranking.** `Strategy.QUALITY` ranks the remaining eligible models. Only
   `small` is left, so it is selected.
4. **Plan.** `FallbackPolicy(max_alternatives=1)` asks for one fallback. No
   other eligible model exists, so the plan holds only the primary.
5. **Execution.** Nothing ran until `runtime.execute`. The plan binds the
   model's revision, so if `small` had been replaced after selection, it
   would not be executed silently.

## Next steps

- Learn the request contracts in [Registration](../guide/registration.md).
- Tune ranking in [Selection](../guide/selection.md).
- Use your framework's model through [Integrations](../integrations/index.md).
