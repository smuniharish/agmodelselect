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
| Feedback Manager rejects the request, for example a redaction policy refuses it or changes a field Feedback Manager protects | `feedback_rejected` |
| The store returns a record that does not match what was submitted | `feedback_rejected` |
| A retracted outcome is not found, or the ID is not an outcome | `not_found` |
| The outcome was already closed, for example resolved | `conflict` |
| An idempotency key is reused for a different report, decision, or record type | `conflict` |
| Loading history would exceed `max_observations` | `limit_exceeded`; no partial history is returned |
| A supplied `FeedbackManager` does not register `FEEDBACK_TYPES` | `invalid_contract` when `AGModelSelect` is created |

Error messages never include stored payloads.

## Record types

`agmodelselect.FEEDBACK_TYPES` declares both record types to Feedback Manager:

- **`agmodelselect.outcome`:** category `completion` or `failure`, target type
  `agmodelselect.deployment`, and the outcome payload model.
- **`agmodelselect.selection`:** category `model_selection`, target type
  `agmodelselect.selection`, and the stored decision model.

Feedback Manager then enforces them for every writer: it rejects a malformed payload or a
category or target type the record type does not allow, and it stops a redaction policy from
adding, removing, or changing any payload field. A redaction policy may add other fields; they
are ignored when records are read.

## Idempotency

Feedback Manager compares a submission with the record already stored under its
`idempotency_key`. It returns the stored record only when the source, category, record type,
target, and every payload field are the same; anything else is a `conflict`, so a reused key
never returns an unrelated record as success. Concurrent submissions with the same key store one
record.

- **Outcomes:** `OutcomeReceipt.replayed` is true for a replay. Only `observed_at` may differ
  between retries; the stored observation time wins.
- **Selection records:** with a key and no explicit `selection_id`, the ID is derived from the
  key, so retrying `SelectionRecordRequest(result=..., idempotency_key=...)` returns the stored
  record with `replayed=True`. An explicit `selection_id` must match the stored one.

## Loading history

`load_history` returns, for each deployment, up to `limit_per_deployment` of its most recently
reported **admissible** outcomes, for the registered deployments or the `keys` you name.
Admissible means received, acknowledged, handled, or resolved. Feedback Manager filters out
rejected (retracted), cancelled, and expired records before the limit is applied, so newer
withdrawn records never push older valid outcomes out. Set `observed_after` to bound the
observation window in the store query.

Deployments are read with Feedback Manager's grouped query, up to 1,000 deployments per call, in
key order. A store designed for scale answers each group in one round trip; the in-memory store
reads the targets one after another. The result and any limit error do not depend on
registration order.

Records that are not valid outcomes are skipped and counted in `FeedbackHistory.invalid_records`:
malformed payloads, records whose target does not match the payload, and records whose Feedback
Manager category contradicts the outcome (a success must be a `completion`, a failure a
`failure`). They never affect ranking.

`max_observations` (default 100,000, at most 1,000,000) caps the whole snapshot. If the
admissible outcomes would exceed it, the call fails with `limit_exceeded` instead of returning a
truncated snapshot; narrow `keys`, lower `limit_per_deployment`, or raise `max_observations`. A
returned `FeedbackHistory` is always complete for the limits requested. If loading history fails,
the application decides whether to select without history.

Outcomes keep `latency_ms` and `cost` as provenance; ranking uses only the outcome, quality, and
confidence. Latency and cost rankings come from deployment profiles and evidence.

## Configuration

`AGModelSelect()` creates an in-memory Feedback Manager that registers `FEEDBACK_TYPES`. To share
a store, use persistence, or attach Feedback Manager's own integrations, pass a configured
instance that registers them too:

```python
from feedback_manager import FeedbackManager, FeedbackManagerConfig

from agmodelselect import FEEDBACK_TYPES, AGModelSelect, RegistrySettings

manager = FeedbackManager(
    FeedbackManagerConfig(store=my_store, feedback_types={**FEEDBACK_TYPES, **my_types})
)
runtime = AGModelSelect(RegistrySettings(feedback_manager=manager))
```

Observation times are stored in Feedback Manager's own `observed_at` field, and record types are
filtered by its `feedback_type` query, so other records under the same target are never read.

## Learning with LearnWeave

Selection uses only the exact-task, exact-deployment history described above. Turning outcomes
into LearnWeave experiences is a separate, opt-in step that never runs unless you set it up.
`agmodelselect.learning.outcome_learning` configures Feedback Manager's template scope resolver
and structured mapper for outcome records; you own the LearnWeave instance, its governance, and
the subscription:

```python
from feedback_manager.learning import LearnWeaveFeedbackBridge, LearnWeaveFeedbackBridgeConfig
from learnweave import LearnWeave

from agmodelselect.learning import OutcomeLearningConfig, outcome_learning

learning = outcome_learning(OutcomeLearningConfig(tenant_id="acme"))
async with LearnWeave() as learnweave:
    manager.subscribe(
        LearnWeaveFeedbackBridge(
            LearnWeaveFeedbackBridgeConfig(
                learnweave=learnweave,
                scope_resolver=learning.scope_resolver,
                mapper=learning.mapper,
            )
        )
    )
    ...  # report outcomes as usual
```

- **Scope:** each outcome becomes an experience in the namespace `agmodelselect:task:<task>` (or
  `agmodelselect:untasked`) of your tenant, so tasks never share experiences.
- **Structure:** the experience's outcome comes from the record's category; `quality`,
  `confidence`, and `latency_ms` become metrics; and its `subject` is the deployment target,
  `<model id>/<version>/<deployment>/<task>`, so patterns are learned per exact deployment.
- **Provenance:** the experience references the Feedback Manager record and keeps the source and
  observation time.
- **Lifecycle:** retracting, cancelling, or expiring the outcome retracts the experience.
- **Quarantine:** selection records and tasks that cannot form a namespace (containing `:`, or
  too long) are not learned.
- **Failure isolation:** the bridge is a Feedback Manager subscriber. With Feedback Manager's
  best-effort failure policy, a LearnWeave failure is reported and the outcome is still stored.

LearnWeave promotes knowledge only after its own evidence and governance checks, for example
corroboration from independent sources and human review. Read active knowledge per deployment
with Feedback Manager's `LearnedKnowledgeReader`, using the deployment targets as subjects:

```python
from feedback_manager.learning import (
    LearnedKnowledgeReader,
    LearnedKnowledgeReaderConfig,
    LearnedKnowledgeRequest,
)

reader = LearnedKnowledgeReader(LearnedKnowledgeReaderConfig(learnweave=learnweave))
learned = await reader.learned(
    LearnedKnowledgeRequest(
        tenant_id="acme", namespace="agmodelselect:task:chat", subjects=frozenset({"chat/2//chat"})
    )
)
```

Learned knowledge is not a selection input. It is a statistical association drawn from the same
outcomes that exact-task history already ranks on, its confidence measures trust in the claim
rather than a success rate, and outcomes are never transferred to another version. Use it for
review, reporting, and deciding which deployments to register or retire.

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
