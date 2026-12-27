# Selection, governance, and explanations

![Selection pipeline](../assets/diagrams/selection-pipeline.png)

Every deployment is checked before anything is ranked. `LLMRequirements` describes the task:
capabilities, modalities, [context and output tokens](evaluation.md#context-and-output),
[generation settings](evaluation.md#generation-settings), `min_knowledge_cutoff`, and
[`required_concurrency`](evaluation.md#concurrency). `ModelFilter` narrows the pool by provider,
group, tag, or lifecycle (see [discovery](discovery.md)).

Specify `SelectionConstraints` for hard rules: estimated cost, P95 latency, minimum benchmark
quality, availability, allowed or denied model IDs, approved versions, allowed data classifications,
location, local or on-premises deployment, accepted metric sources, and evidence freshness (see
[freshness](evidence.md#freshness)). Set `LLMRequirements.data_classification` to check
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

Pass `ModelSelectionRequest(history=HistoricalFeedback(...))` to add a `historical_feedback`
dimension built from [reported execution outcomes](feedback.md) for the same task and exact
deployment key. Its `weight` is relative to the strategy's weights, and history is scored only
once its summed confidence reaches `min_samples`. It reorders eligible deployments and never
changes eligibility; `feedback_influenced` on the result says whether it changed the ranking.
Without history, selection uses only profiles and evidence.

Missing, insufficient, or excluded history is unknown performance, never a score of zero. History
refines the strategy's evidence rather than replacing it: under `last` and `ignore`, a deployment
with no known strategy metric ranks after deployments with one, whatever its history. Among
deployments with no known strategy metric, an unknown history ranks below a good record and above
a poor one. See [missing history](feedback.md#missing-history-is-not-poor-performance).

The result includes the applied strategy, weights, constraints, custom policy ID, and the
`evaluated_at` time used for freshness, with each
candidate's checks, rejections, evidence, and (for eligible candidates) ranking contributions.
Alternatives explain why they ranked below the winner. The `selected` field can be null. If
selected, `selected.model` is the exact reference registered by the application; serializing the
decision omits runtime objects and custom metadata.
