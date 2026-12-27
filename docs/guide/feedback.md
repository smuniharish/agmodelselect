# Outcome feedback

Selection answers "which deployment should run this task?" before anything runs. Outcome
feedback closes the loop: after the application runs the selected model, it reports what
actually happened, and later selections for the same task can rank deployments by that record.

AGModelSelect stores and retrieves feedback through
[Feedback Manager](https://pypi.org/project/feedback-manager/), a required dependency. Feedback
Manager owns the records, their lifecycle (received, acknowledged, handled, resolved, rejected,
cancelled, expired), idempotency, tenancy, and its subscriber and learning integrations. AGModelSelect
only translates its own selection and outcome contracts into Feedback Manager requests, so it does
not keep a second feedback store or reimplement that lifecycle.

## Lifecycle

1. `select` evaluates hard constraints, then ranks the eligible deployments.
2. Optionally, `record_selection` stores the decision. It records what was chosen, not whether the
   model ran or succeeded.
3. The application runs the selected model itself.
4. `report_outcome` stores the result: `success` (optionally graded with `quality` from 0 to 1) or
   `failure`, with the exact deployment key, task, observation time, confidence, and source.
   `selection_id` links it to a recorded decision; `latency_ms` and `cost` are kept as provenance.
5. Before a later selection, `load_history` returns an immutable `FeedbackHistory` snapshot for one
   task. Pass it as `ModelSelectionRequest(history=HistoricalFeedback(history=...))`.
6. To correct a mistaken report, call `retract_outcome` and report the correct outcome separately.

<!-- fmt: off -->
```python
--8<-- "examples/outcome_feedback.py"
```
<!-- fmt: on -->

Selection stays synchronous and never reads or writes feedback on its own. The feedback operations
are `async` because Feedback Manager's API is asynchronous. Because history is passed in as an
explicit snapshot, the same request and snapshot always produce the same ranking.

## How history affects ranking

History is a ranking input only. Hard constraints are evaluated first and cannot be overridden: a
deployment that is declared or observed unavailable, lacks a required capability, exceeds a context,
output, cost, latency, or governance limit, or fails a custom policy stays rejected whatever its
record says. Among eligible deployments, a deployment's history contributes one
`historical_feedback` score component:

- **Task scope:** a snapshot holds outcomes for exactly one task, which must equal the request's
  task. Outcomes for other tasks never apply.
- **Version scope:** outcomes apply only to the exact `ModelKey` (ID, version, and deployment) they
  were reported for. A new version starts without history; nothing is assumed about how it compares
  with the previous one.
- **Freshness:** outcomes dated after `evaluated_at` plus `FreshnessPolicy.max_future_skew` are
  excluded, as are outcomes older than `HistoricalFeedback.max_age` when it is set.
- **Confidence:** each outcome's utility (its quality, 1 for an ungraded success, 0 for a failure)
  is averaged, weighted by its `confidence`. The history is used only when the summed confidence
  reaches `min_samples` (default 3), so a single low-confidence observation cannot dominate. Below
  that threshold, it is reported as `insufficient` and ignored.
- **Weight:** `HistoricalFeedback.weight` is relative to the strategy's ranking weights.

A deployment without usable history is scored on its other inputs alone; it is not penalized.
`CandidateScore.feedback` reports each candidate's history status, sample count, utility,
exclusions, and the Feedback Manager record IDs it used. `ModelSelectionResult.feedback_influenced`
is true, and the explanation says so, only when history changed the order compared with the same
request without history. `known_weight`, which drives `MissingMetricPolicy.LAST`, excludes history.

## Cold start and failures

No feedback, an empty store, or outcomes that are all stale, future-dated, insufficient, or for
another version are normal states. Selection then uses profiles and evidence alone. Nothing is
invented to fill the gap.

Failures are explicit:

| Situation | Result |
| --- | --- |
| The Feedback Manager store fails | `feedback_unavailable`; nothing is treated as recorded or retrieved |
| Feedback Manager rejects the request (for example, a redaction policy refuses it) | `feedback_rejected` |
| A retracted outcome is not found, or the ID is not an outcome | `not_found` |
| The outcome was already closed, for example resolved | `conflict` |
| An idempotency key already belongs to a different kind of record | `conflict` |

Reusing an `idempotency_key` with the same kind of record returns the stored record. When loading
history, records that cannot be read as outcomes are skipped and counted in
`FeedbackHistory.invalid_records`. Rejected (retracted), cancelled, and expired records are never
loaded. If loading history fails, the application decides whether to select without history.

## Configuration

`AGModelSelect()` creates an in-memory `FeedbackManager()`. To share a store, use persistence,
or attach Feedback Manager's own integrations, pass a configured instance:

```python
from feedback_manager import FeedbackManager, FeedbackManagerConfig

manager = FeedbackManager(FeedbackManagerConfig(store=my_store))
runtime = AGModelSelect(RegistrySettings(feedback_manager=manager))
```

`load_history` returns up to `limit_per_deployment` of each deployment's most recently reported
outcomes, for the registered deployments or the `keys` you name. Set `observed_after` to bound
the observation window in the store query, so old outcomes do not use up the limit. Observation
times are stored in Feedback Manager's own `observed_at` field, and record types are filtered by
its `feedback_type` query, so other records under the same target are never read.

## Learning and retrieval

Learning from accumulated feedback, and retrieval, embedding, and reranking, belong to LearnWeave
and RetrievalLoom. Feedback Manager integrates them (for example through its LearnWeave bridge), so
AGModelSelect does not depend on them directly and does not reimplement those capabilities. Its own
use of history is the transparent, confidence-weighted average described above.

## Observability with AGXAI

[AGXAI](https://pypi.org/project/agxai/) is installed with AGModelSelect; record decisions in an
active AGXAI run with the recorder:

```python
from agmodelselect.observability import AGXAISelectionRecorder, SelectionTraceRequest

recorder = AGXAISelectionRecorder(xai_runtime)
with xai_runtime.activate_run(run):
    await recorder.record(SelectionTraceRequest(result=decision))
```

The recorder adds one evidence item per ranked or rejected candidate (rank, score contributions,
history summary, freshness, and rejection reasons) and a routing decision that references them. It
only reads the finished result, so it cannot change eligibility or ranking. AGXAI errors propagate
to the caller. `import agmodelselect` does not load `agmodelselect.observability`, so AGXAI is
imported only when you record decisions.
