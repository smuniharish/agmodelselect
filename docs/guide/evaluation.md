# Evaluation

```python
result = runtime.evaluate(ModelEvaluationRequest(key=key, requirements=requirements))
```

`evaluate` checks one model against `ModelRequirements` and returns whether it
is eligible, the evidence used, and every rejection reason. `select` runs the
same evaluation on every candidate.

## Requirements

`ModelRequirements` combines three parts:

- `filters`: the same `ModelFilter` that discovery uses, including mandatory
  capabilities and acceptable modalities.
- `constraints`: `HardConstraints`, the rules a model must satisfy.
- `task`: an optional task ID that scopes evidence.

## Hard constraints

| Field | Rejects a model when |
| --- | --- |
| `min_quality` | Quality is below the limit, or unknown |
| `max_cost`, `max_latency`, `max_memory` | The metric is above the limit, or unknown |
| `available_resources` | The model requires a resource label, such as `gpu` or `region.eu`, that isn't listed |
| `require_healthy` | The lifecycle state is not `available` |
| `require_execution` | No non-streaming execution is attached |
| `metric_sources` | Evidence from other sources is ignored for limits and ranking |

Disabled and unavailable models are always ineligible. Without
`require_healthy`, `degraded` and not-yet-checked models are eligible.

A hard limit rejects both a violating value and an unknown one. A missing
cost is never treated as free.

## Rejection reasons

Each `RejectionReason` has a stable `code` and the `field` it concerns:

| Code | Meaning |
| --- | --- |
| `filter_mismatch` | A filter such as category, provider, or tag did not match |
| `missing_capability` | A required capability is absent |
| `incompatible_modality` | A required input or output modality is absent |
| `unavailable` | The model is disabled or unavailable |
| `health_not_confirmed` | `require_healthy` is set and the model is not `available` |
| `execution_not_attached` | `require_execution` is set and nothing can run it |
| `resource_unavailable` | A required resource label is not available |
| `unknown_metric` | A hard limit applies to a metric with no evidence |
| `metric_limit` | A known metric breaks a hard limit |

## Evidence precedence

Evidence is declared, estimated, or measured, and can be scoped to a task.
For each metric:

1. Task-specific evidence wins over generic evidence.
2. Within the same scope, measured wins over estimated, which wins over
   declared.
3. If a configured `MetricEvaluator` supplies evidence for the exact same
   metric, source, and task, its entry wins.

AGModelSelect does not compute benchmark results or convert units. The
returned `DecisionEvidence` lists the metrics used, the metrics that are
unknown, the optional capabilities matched, and whether execution is
attached.

## Metric evaluators

`RuntimeConfig(evaluator=...)` adds organization-specific evidence, for
example measured latency from your monitoring system. The evaluator runs
during `evaluate` and `select` only. It receives copies of the metadata and
task requirements, and returns at most 128 metrics. Keep it deterministic and
bounded, and don't run inference or other side effects there if selection
must stay side-effect-free. If it raises, the operation fails with
`backend_failure`; if it returns invalid data, with `invalid_output`.
