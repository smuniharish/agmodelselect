# Selection

`runtime.select(ModelSelectionRequest(...))` evaluates every registered
model, removes ineligible ones, ranks the rest, and optionally plans
fallbacks. It never calls a model.

## Request shape

```python
ModelSelectionRequest(
    requirements=ModelRequirements(
        filters=ModelFilter(...),  # category, capability, provider, modality, tags, metadata
        constraints=HardConstraints(...),  # mandatory limits
        task="support-triage",  # optional evidence scope
    ),
    policy=SelectionPolicy(strategy=Strategy.BALANCED, missing_metrics=MissingMetricPolicy.LAST),
    fallback=FallbackPolicy(max_alternatives=2),
    candidate_limit=10_000,
)
```

## Eligibility (hard)

A model is rejected, with a `RejectionReason`, when any of these fail:

| `RejectionCode` | Cause |
| --- | --- |
| `filter_mismatch` | Category, provider, framework, lifecycle, tag, or metadata filter |
| `missing_capability` | A `required` capability is not declared |
| `incompatible_modality` | Requested input or output modalities are not covered |
| `unavailable` | Lifecycle is `disabled`, `unavailable`, or `unregistered` |
| `health_not_confirmed` | `require_healthy=True` and lifecycle is not `available` |
| `execution_not_attached` | `require_execution=True` and no non-streaming execution |
| `resource_unavailable` | `requires_resources` is not a subset of `available_resources` |
| `unknown_metric` | A hard limit is set and the metric has no allowed evidence |
| `metric_limit` | The known value violates `min_quality`, `max_cost`, `max_latency`, or `max_memory` |

Hard limits use these units: quality in `[0, 1]` (higher is better); cost
in USD per comparable invocation; latency in milliseconds; memory in
megabytes. agmodelselect does not convert units.

## Evidence

Each `EvaluationMetric` has a `source`: `declared`, `estimated`, or
`measured`. For each metric, task-scoped evidence beats generic evidence;
within a scope, `measured` beats `estimated` beats `declared`.
`HardConstraints.metric_sources` restricts which sources count. A
`MetricEvaluator` configured on `RuntimeConfig(evaluator=...)` can add
evidence; its entry wins at the exact same metric, source, and task.

## Ranking (soft)

| `Strategy` | Value | Weights |
| --- | --- | --- |
| `QUALITY` | `best_quality` | quality |
| `COST` | `lowest_cost` | cost |
| `LATENCY` | `lowest_latency` | latency |
| `BALANCED` | `balanced` | quality, cost, latency equally |
| `CAPABILITY` | `capability_first` | fraction of `optional` capabilities matched |
| `WEIGHTED` | `weighted` | `SelectionPolicy(weights=SoftPreferences(...))`, at least one positive |

Metrics are min-max scaled over the eligible candidates only, so a score is
meaningful only within one result. Uniform known values tie. Remaining ties
break by exact model ID, then version.

`MissingMetricPolicy` decides what happens when a weighted metric is unknown:

| Value | Effect |
| --- | --- |
| `last` (default) | Counts as the worst value; more known weight ranks first on ties |
| `ignore` | Left out of that candidate's denominator |
| `reject` | The candidate is rejected with `unknown_metric` |

A candidate with no known weighted metric has `score=None` and ranks last.

## Result

- `selected`: a `CandidateScore` (`evaluation`, `score`, `rank`) or `None`.
- `alternatives`: the other eligible candidates in rank order.
- `rejected`: every ineligible `ModelEvaluationResult` with its reasons.
- `plan`: an `ExecutionPlan` when the winner has execution attached;
  `None` otherwise.
- `explanation`: one sentence stating the strategy and tie-break rules.

`candidate_limit` raises `AGModelSelectError` with `limit_exceeded` instead
of truncating a large registry.

## Fallback planning

`FallbackPolicy(max_alternatives=n)` adds up to `n` ranked, eligible,
executable alternatives with the same category as the winner. Each target
is pinned to its registry revision. The plan is a snapshot of one decision,
not an authorization token; restrict who can create plans.

## Evaluate one model

`runtime.evaluate(ModelEvaluationRequest(key=..., requirements=...))` returns
the same eligibility, rejections, and evidence for one model without
ranking.
