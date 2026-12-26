# Changelog

All notable changes are listed here. The project follows
[semantic versioning](https://semver.org/).

## 0.2.0

- Added deployment descriptors to `LLMProfile`: `provider`, `description`, `knowledge_cutoff`,
  `generation` (`GenerationSettings`: reasoning effort, thinking budget, temperature, top-p,
  top-k, penalties, and seed, as configured on the registered client) and declared `benchmarks`.
  `LLMRequirements.generation` (`GenerationRequirements` with `ParameterBounds` and
  `EffortBounds`) and `LLMRequirements.min_knowledge_cutoff` are hard constraints, and
  `ModelFilter.providers` filters by provider. `ReasoningEffort` orders the OpenAI, Anthropic,
  and Gemini effort levels on one scale. `DecisionEvidence` reports `generation` and
  `knowledge_cutoff`.
- `BenchmarkEvidence.task` is optional. An unscoped score applies to every task, a task-scoped
  score outranks it for that task, and a benchmark requirement no longer needs a request `task`.
- Added outcome feedback through Feedback Manager (`feedback-manager>=0.4.1`), now a required
  dependency. `record_selection` stores a decision, `report_outcome` stores how an execution went,
  `retract_outcome` withdraws a report, and `load_history` returns a `FeedbackHistory` snapshot for
  one task. Pass it as `ModelSelectionRequest.history` to add a confidence-weighted
  `historical_feedback` ranking component. It only reorders eligible deployments and applies only
  to the same task and exact deployment key, including the version. `CandidateScore.feedback` and
  `ModelSelectionResult.feedback_influenced` report its effect. `RegistrySettings.feedback_manager`
  accepts a configured manager, and the new error codes are `feedback_unavailable` and
  `feedback_rejected`.
- Added the optional `observability` extra (`agxai>=2.0.2`) and
  `agmodelselect.observability.AGXAISelectionRecorder`, which records finished decisions as AGXAI
  evidence and decisions. The core never imports it.
- Breaking: removed `FeedbackEvidence`, which was stored but never used. Report outcomes with
  `report_outcome` instead.
- Breaking: removed the `ModelRuntime` alias. Use `AGModelSelect`.
- Breaking: a profile that declares `unavailable` is now always excluded. Previously, fresh
  `available` evidence overrode it, and stale evidence turned it into `unknown`, which passed the
  default soft availability check. The rejection field is now `profile.availability`, which
  separates it from observed unavailability (`availability`). Migration: if you declared
  `unavailable` only as a starting state until evidence arrives, declare `unknown` (the default)
  instead. To re-enable a switched-off deployment, call `update` with a new profile. Stale or
  future-only availability evidence is reported as `unknown` for any other declaration, including
  when no age limit is set.
- Fixed freshness classification when both stale and future-dated observations exist:
  `DecisionEvidence.freshness` and the rejection code now follow the newest unusable observation,
  instead of always reporting `stale`.
- Corrected the security documentation on evidence provenance: only performance and benchmark
  evidence carry a `source` and a task scope.
- Added `LLMRequirements.required_concurrency`. A deployment qualifies only when its known
  capacity (`DeploymentLimits.max_concurrency`, otherwise fresh `concurrency_limit` evidence) meets
  the request. Unknown capacity is rejected. `DecisionEvidence.concurrency` reports the check.
- Added `FreshnessPolicy` (`SelectionConstraints.freshness`), with independent maximum ages for
  availability, performance, and benchmark evidence plus a future-skew tolerance. There are no age
  limits by default. Stale and future-dated evidence is treated as missing, reported in
  `DecisionEvidence.freshness`, and rejected by hard limits with the new `stale_evidence` and
  `future_evidence` codes.
- Added `EvaluationOptions.evaluated_at` for deterministic freshness. Evaluation and selection
  results now include `evaluated_at`. Evidence timestamps are normalized to UTC.
- Added `RegistrySettings(max_evidence_records=1000)`, passed as `AGModelSelect(settings)`, which
  bounds evidence history per deployment and evicts the oldest observations first.
  `EvidenceReceipt` gained `evicted`.
- Added `RegistrySettings.max_models` (default 10,000). Registration beyond it fails with
  `limit_exceeded`.
- Added `ModelRecord.revision`. `ModelUpdateRequest.expected_revision` and
  `ModelUnregistrationRequest.expected_revision` enable compare-and-swap writes that fail with the
  new `conflict` error code.
- Added `EvidenceAdmissionPolicy` (`RegistrySettings.evidence_admission`), an application rule that
  vets each evidence batch before storage. A denied batch raises the new `admission_denied` code.
- Breaking: `get` returns evidence ordered by `observed_at`, not ingestion order. Evidence dated
  after the evaluation time is no longer used, even without a freshness policy.
- Rewrote the security documentation and issue templates for the selection-only architecture, and
  removed unused documentation styles.

## 0.2.0.dev0

- Breaking: AGModelSelect now selects LLM deployments only. Register an `LLMProfile` with the
  original model reference through composition or `SelectableLLM`. `ModelRuntime` is still an alias
  for the new `AGModelSelect` facade, but old request types and execution methods are removed.
- Added token pricing, context and output budgets, availability, governance, deployment grouping,
  scoped benchmark evaluation, external evidence history, and explainable ranking.
- Removed inference, retries, streaming operations, provider bridges, provider/framework criteria,
  embedding and reranking contracts, built-in database stores, and required ecosystem packages.
  Existing deployments must be registered again from application-owned profiles and references.

## 0.1.0.dev0

- Added required integrations with AGXAI, feedback-manager, Resourcera, and
  Sufficiency Engine for selection provenance, measured quality feedback,
  resource-aware execution admission, and task-readiness assessment.
- Set the supported Python range to 3.12–3.14 and removed the CrewAI extra,
  whose Pydantic constraint conflicts with the required ecosystem packages.
- Added the in-memory model registry and the `MetadataStore` base class for
  metadata-only storage with revision compare-and-swap writes.
- Added durable SQLite, PostgreSQL (`postgres` extra), and Redis (`redis`
  extra) metadata stores in `agmodelselect.stores`.
- Added typed language, reasoning, embedding, and reranking categories, discovery, metric evidence, deterministic selection, and
  revision-bound fallback plans.
- Added sync and async execution, async streaming, health probes, and safe observability hooks.
- Added optional LangChain, Agno, and OpenAI 3.x bridges and runnable examples.
- Updated the optional OpenAI SDK extra to 3.x and the offline transport example to `httpx2`.
- Added the documentation site (Zensical, Read the Docs) with diagrams rendered to PNG.
- Added the `agmodelselect` and `agmodelselect-extend` Agent Skills.
