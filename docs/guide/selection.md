# Selection

```python
decision = runtime.select(
    ModelSelectionRequest(
        requirements=requirements,
        policy=SelectionPolicy(strategy=Strategy.BALANCED),
        fallback=FallbackPolicy(max_alternatives=2),
    )
)
```

![Selection pipeline: filters, then hard constraints reject with reasons, soft preferences rank the eligible models, a deterministic tie-break orders them, and an optional revision-bound fallback plan follows](../assets/diagrams/selection-pipeline.png){ .diagram }

## Hard constraints before soft preferences

The engine first removes every model that fails a filter or hard constraint
(see [Evaluation](evaluation.md)). Only eligible models are ranked or used to
normalize metrics. A hard constraint is never traded for a better score.

## Strategies

| Strategy | Member | Soft objective |
| --- | --- | --- |
| `best_quality` | `Strategy.QUALITY` | Maximize quality |
| `lowest_cost` | `Strategy.COST` | Minimize cost |
| `lowest_latency` | `Strategy.LATENCY` | Minimize latency |
| `balanced` | `Strategy.BALANCED` | Equal weights for quality, cost, and latency |
| `capability_first` | `Strategy.CAPABILITY` | Maximize the fraction of optional capabilities matched |
| `weighted` | `Strategy.WEIGHTED` | `SoftPreferences` weights for any combination of quality, cost, latency, memory, and optional capabilities |

Numeric objectives are min-max scaled against the eligible candidates. If all
known values are equal, they tie. Optional capability coverage counts only
when optional capabilities were requested. `balanced` is the default.
`SelectionPolicy(strategy=Strategy.WEIGHTED, weights=SoftPreferences(...))`
needs at least one positive weight, and other strategies reject `weights`.

A score is meaningful only relative to that candidate set, evidence, and
policy. Don't compare scores across selection requests.

## Missing metrics

`SelectionPolicy(missing_metrics=...)` decides what an unknown soft metric
does:

| Policy | Effect |
| --- | --- |
| `last` (default) | The candidate ranks below every known value, with evidence coverage as a tie-break |
| `ignore` | The metric is left out of that candidate's score |
| `reject` | The candidate is rejected with `unknown_metric` |

A candidate with no active evidence has an unknown score.

## Ties and limits

After scoring, the exact ID and then the exact version break any remaining
tie, so the same registry and request always give the same decision.

`candidate_limit` (default 10,000) caps how many models a selection may
evaluate. A selection that would exceed it fails with `limit_exceeded` rather
than silently evaluating only some models.

## The decision

`ModelSelectionResult` contains:

- `selected`: the winning `CandidateScore`, or `None` when nothing is
  eligible;
- `alternatives`: the other eligible candidates, ranked;
- `rejected`: every ineligible candidate's evaluation, with its reasons;
- `plan`: the `ExecutionPlan`, when the winner has execution attached;
- `strategy` and `explanation`: the policy used, in words.

If `selected` is `None`, report the rejections. Never fall back to a model
that wasn't in the decision.

## Fallback plans

Request a plan with `FallbackPolicy(max_alternatives=...)`, from 0 (the
default, primary only) to 10. Only ranked,
eligible models with execution attached and the same category as the
primary are included. Each `ExecutionTarget` binds the model's revision, so
a model that is updated or replaced after selection is not silently run.

A plan records a decision snapshot. It is neither an authorization token nor
a fresh measurement. Restrict plan creation to trusted callers, and select
again when evidence changes. Planning never executes anything; see
[Execution](execution.md) for how a plan is used.
