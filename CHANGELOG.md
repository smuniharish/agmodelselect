# Changelog

All notable changes are listed here. The project follows
[semantic versioning](https://semver.org/).

## Unreleased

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
