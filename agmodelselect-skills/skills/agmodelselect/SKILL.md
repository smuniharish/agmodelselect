---
name: agmodelselect
description: Register existing LLM deployments, discover and evaluate candidates, select models using hard constraints and ranking preferences, record external model evidence, and rank by reported execution outcomes with AGModelSelect.
metadata:
  version: "0.2.0"
---

# AGModelSelect

1. Use `AGModelSelect()` and `ModelRegistrationRequest(profile=..., model=...)`. Keep the application's
   original object. Give each deployment an exact `model_id`, `version`, and `deployment`.
2. Describe each deployment in `LLMProfile`: provider, description, limits, pricing, configured
   `generation` settings (reasoning effort, thinking budget, sampling), and declared `benchmarks`.
   Set `LLMRequirements` capabilities, modalities, token estimates, `generation` bounds,
   `min_knowledge_cutoff`, benchmark, and
   `required_concurrency`. Use `SelectionConstraints` for limits that cannot be traded off,
   including `FreshnessPolicy` maximum evidence ages. Never guess a price, capability, capacity,
   or benchmark result. Unknown, stale, or future-dated evidence never satisfies a hard limit.
3. Use `discover` to find eligible deployments, `evaluate` for one deployment, or `select` for ranked
   candidates and explanations. Handle `selected is None` explicitly.
4. Hand `decision.selected.model` back to the application. Do not instruct AGModelSelect to invoke it.
5. Append external observations using `record_evidence` or `refresh`; raw observations do not
   become ranking aggregates automatically. History is bounded by
   `RegistrySettings.max_evidence_records`, so keep raw telemetry in an observability system.
   Use `EvidenceAdmissionPolicy` to admit only trusted evidence, and pass `expected_revision`
   on updates that must not overwrite a concurrent change.
6. After the application runs the selected model, `await report_outcome(...)` with the exact key,
   task, outcome, and observation time. Load history with `await load_history(...)` and pass it as
   `ModelSelectionRequest(history=HistoricalFeedback(history=...))`. History only reorders
   eligible deployments; never report success just because a selection was made. Reuse an
   `idempotency_key` only to retry the identical report (`OutcomeReceipt.replayed` is then true);
   any changed field is a `conflict`. A custom `FeedbackManager` must register
   `agmodelselect.FEEDBACK_TYPES`; for multi-tenant use, pass `manager.for_tenant(...)` to one
   runtime per tenant. If `load_history` raises `limit_exceeded`, narrow `keys` or
   `limit_per_deployment` or raise `max_records`; it never returns partial history. Missing
   history is unknown performance, never a zero score.
7. To learn from outcomes, the application may subscribe Feedback Manager's
   `LearnWeaveFeedbackBridge` with the resolver and mapper from
   `agmodelselect.learning.outcome_learning(...)`, and read reviewed knowledge with Feedback
   Manager's `LearnedKnowledgeReader`. This is opt-in and never changes eligibility or ranking.

See the [user guide](https://agmodelselect.readthedocs.io/en/latest/guide/) for request contracts.
