# Changelog

All notable changes are listed here. The project follows
[semantic versioning](https://semver.org/).

## 0.1.0

First public release.

- `AGModelSelect` registers LLM deployments as typed `LLMProfile`s next to the application's own
  model object, by composition or through the optional `SelectableLLM` base class. Selection
  returns that same object, never a wrapper. Every operation (`register`, `update`, `unregister`,
  `get`, `list`, `discover`, `evaluate`, `select`, `record_evidence`, `refresh`,
  `record_selection`, `report_outcome`, `retract_outcome`, `load_history`) takes one validated
  request object.
- Profiles describe the provider, description, knowledge cutoff, capabilities, modalities,
  context and output limits, token pricing, declared performance and benchmarks, concurrency, data
  classifications, location, deployment groups, and the generation settings the client sends
  (`GenerationSettings`: reasoning effort, thinking budget, temperature, top-p, top-k, penalties,
  and seed). `ReasoningEffort` orders the OpenAI, Anthropic, and Gemini effort levels on one
  scale.
- Hard constraints decide eligibility before anything is ranked: capabilities, modalities,
  context and output budgets, cost, latency, concurrency, availability, generation bounds
  (`GenerationRequirements`), knowledge cutoff, allow and deny lists, approved versions, data
  classification, location, and `CustomPolicy`. Unknown, stale, or future-dated evidence never
  satisfies a hard limit, and a profile declared `unavailable` is always excluded. Pricing applies
  only from its `effective_date` (UTC); before then, cost is unknown
  (`CostStatus.pricing_not_effective`).
- Eligible deployments are ranked by the `quality_first`, `cost_first`, `latency_first`,
  `balanced`, `capability_first`, or `weighted` strategy. Results list score contributions,
  rejected candidates with reasons, missing evidence, and `DecisionEvidence`; identical requests
  and evidence always give identical results.
- Availability, benchmark, performance, and telemetry evidence is recorded with timestamps and
  sources, bounded per deployment, vetted by `EvidenceAdmissionPolicy`, and aged by
  `FreshnessPolicy`. Benchmarks may be general or scoped to a task; a task-scoped score outranks a
  general one.
- Outcome feedback is stored by Feedback Manager (`feedback-manager`, a required dependency).
  `record_selection` stores a decision, `report_outcome` stores how the application's execution
  went, `retract_outcome` withdraws a report, and `load_history` returns a `FeedbackHistory`
  snapshot. Passed to `select`, it adds a confidence-weighted ranking component scoped to the same
  task and exact model version, and never makes an excluded deployment eligible.
  `FEEDBACK_TYPES` registers both record types with Feedback Manager, which then validates their
  payloads, keeps redaction policies from altering them, and treats an idempotency key reused with
  any changed field as a `conflict`; `OutcomeReceipt` and `SelectionRecord` report whether a
  submission was a replay. Every stored selection and outcome record is checked against the
  submission, envelope and payload, before it is reported as stored. History filters out withdrawn
  records in the store query before applying `limit_per_deployment`, reads deployments with
  grouped queries of up to 1,000, skips and counts invalid records, and reads a deployment again
  with a larger limit so invalid records never displace older valid ones. `max_records` bounds
  every record read, and loading fails with `limit_exceeded` instead of returning partial history.
  Missing, insufficient, or excluded (`HistoryStatus.excluded`) history is unknown performance,
  never a zero score.
- `RegistrySettings.feedback_manager` accepts a tenant-scoped manager from
  `FeedbackManager.for_tenant`. Records are written, read, and retracted only within its tenant; a
  base manager uses only records without a tenant.
- `agmodelselect.learning.outcome_learning` configures Feedback Manager's template scope resolver
  and structured mapper so its LearnWeave bridge turns outcomes into task-scoped,
  provenance-bearing experiences learned per deployment, readable with Feedback Manager's
  `LearnedKnowledgeReader`. Nothing learned flows back into selection.
- `AGXAISelectionRecorder` (in `agmodelselect.observability`) records finished decisions, their
  evidence, and their alternatives with AGXAI, a required dependency, without changing the result.
- Registry writes support compare-and-swap through `expected_revision`, and `RegistrySettings`
  bounds the number of models and stored evidence records.
- The `agmodelselect` and `agmodelselect-extend` Agent Skills, runnable examples, and the
  documentation site.
