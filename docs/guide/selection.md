# Selection, governance, and explanations

![Selection pipeline](../assets/diagrams/selection-pipeline.png)

Specify `SelectionConstraints` for hard rules: estimated cost, P95 latency, minimum benchmark
quality, availability, allowed or denied model IDs, approved versions, allowed data classifications,
location, local or on-premises deployment, and evidence freshness (see
[freshness](evidence.md#freshness)). `LLMRequirements.required_concurrency` adds a
[capacity check](evaluation.md#concurrency). Set `LLMRequirements.data_classification` to check
the requested classification against deployment permissions. Deny rules still apply if a model
appears in an allowlist. Disabled and explicitly unavailable deployments never qualify; require
confirmed availability to also exclude unknown and degraded deployments. Otherwise unknown
availability is marked `unknown_allowed`, not confirmed as available.

For an application-specific rule, pass a `CustomPolicy` with an ID and a callable that receives a
`PolicyRequest`. The callable sees a detached profile and decision evidence, never the live model.
Return a boolean; `False` produces a structured rejection and cannot be reversed by a high score.
It is only called for candidates that passed the built-in checks. Keep policy functions trusted,
deterministic, and side-effect-free.

| Strategy | Weighted dimensions |
| --- | --- |
| `quality_first` | Matching benchmark |
| `cost_first` | Comparable estimated token cost |
| `latency_first` | P95 latency in milliseconds |
| `balanced` | Equal weights for quality, cost, and latency |
| `capability_first` | Fraction of requested preferred capabilities satisfied |
| `weighted` | Explicit weights for quality, cost, latency, context, throughput (tokens/s), and preferred capabilities |

Weighted metrics are min-max normalized across eligible deployments; equal known values yield a
utility of 1. Lower cost and latency score higher. `last` ranks by known weight before score,
`ignore` compares scores using only known dimensions, and `reject` rules out a candidate if a
weighted metric is unknown. A score of `None` means no scoring dimension was known. Ties use
model ID, version, then deployment. None of these policies bypass a hard check.

The result includes the applied strategy, weights, constraints, custom policy ID, and the
`evaluated_at` time used for freshness, with each
candidate's checks, rejections, evidence, and (for eligible candidates) ranking contributions.
Alternatives explain why they ranked below the winner. The `selected` field can be null. If
selected, `selected.model` is the exact reference registered by the application; serializing the
decision omits runtime objects and custom metadata.
