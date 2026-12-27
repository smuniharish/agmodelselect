--8<-- "SECURITY.md"

## Trust model

AGModelSelect is an in-process selection library. It decides which registered deployment is
eligible and best ranked; the application then calls that deployment with its own client.

```text
Application --(one validated request)--------------> AGModelSelect
AGModelSelect --(decision + exact model reference)--> Application
Application --(its own client call)---------------> provider or local model
Observability system --(summaries, via the app)----> AGModelSelect evidence
```

The library never sits on the request path between the application and a provider.

## What the library guarantees

### Opaque, application-owned model references

A registered model object is stored as an opaque reference and returned unchanged, by identity,
in `RegisteredModel`, `ModelGetResult`, and `CandidateScore`. The registry does not call, inspect,
wrap, copy, or serialize it. With `SelectableLLM` registration, the registry reads the `profile`
and `model` properties once, when the deployment is registered; after that, it holds no reference
to the wrapper.

### No invocation and no provider code

The package does not import any provider SDK or agent framework. It makes no network calls. It
does not run inference, health checks, retries, streaming, or fallback. A provider outage is
visible to the library only through evidence that the application records.

### Profiles are separate from runtime objects

`LLMProfile`, evidence, and decision contracts are frozen Pydantic models, and they are what gets
serialized. Model objects are excluded from serialization and from `repr`. Nothing in a
profile or in evidence metadata is imported, unpickled, or executed.

### Validated input and credential-field rejection

Every public operation takes exactly one validated request. Contracts forbid unknown fields,
reject non-finite numbers, and omit input values from validation messages. Profile and evidence
`metadata` reject credential field names at any nesting depth: API key, access token,
authorization, client secret, password, private key, refresh token, and secret key. Matching
ignores case and punctuation, so `API-Key` and `client_secret` are both rejected. This check
matches key names only; it cannot detect a secret placed in a value, description, or identifier.

### Custom policy isolation

A `CustomPolicy` runs only for a deployment that has passed every built-in check. It receives a
`PolicyRequest` containing deep copies of the profile and decision evidence, never the model
object, so it cannot mutate registry state through its input. A non-boolean return raises
`AGModelSelectError` with `invalid_output`. An exception raised by the policy propagates
unchanged. A policy runs with the application's privileges, so use only trusted code.

### Registry concurrency and update semantics

All registry reads and writes are serialized by a reentrant lock, so each registration, update,
unregistration, and evidence batch is applied atomically.

- Profiles are revalidated into private copies on write. Reads return deep copies of profiles
  and evidence, so callers cannot mutate stored state.
- `update` replaces the profile, lifecycle, and optional model of an existing key, keeps its
  evidence, and increments its `revision`. Pass `expected_revision` to `update` or
  `unregister` for a compare-and-swap write. A concurrent change since that revision fails
  with `conflict`, and nothing is changed. Writes that omit it overwrite unconditionally.
- An evidence batch is validated in full before the lock is taken. That includes the check
  that a benchmark's `model_version` matches the key. A single invalid record rejects the whole
  batch.
- Discovery and selection evaluate an immutable snapshot of the entries. A concurrent write
  never produces a mixed view.
- `unregister` removes the entry, which releases its stored evidence and model reference.

### Evidence provenance, freshness, and integrity

Every evidence record carries an aware `observed_at` timestamp, normalized to UTC, and a
`reference` naming where it came from. Naive timestamps are rejected. Only performance and
benchmark evidence carry a `source` (how the value was obtained) and a task scope:

| Evidence type | `source` | Task scope | Used by evaluation |
| --- | --- | --- | --- |
| `PerformanceEvidence` | `measured`, `estimated`, `declared`, or `unknown` (no value) | Optional `task` | Per-metric performance and concurrency capacity |
| `BenchmarkEvidence` | `measured`, `estimated`, or `declared` | Optional `task` | Quality, for the requested benchmark |
| `AvailabilityEvidence` | None | None | Availability status |
| `TelemetryEvidence` | None | None | Retained only; never aggregated |

- `SelectionConstraints.metric_sources` limits which sources can satisfy a performance or
  benchmark value. A performance record with an `unknown` source carries no value, so it only
  marks the metric as unknown. Availability and telemetry evidence have no source, so
  this setting does not filter them.
- Performance and benchmark evidence scoped to another task is ignored; unscoped evidence applies
  to every task, and evidence scoped to the requested task outranks it. Other evidence types apply
  to every task. Performance and benchmark values declared in the profile compete with recorded
  evidence under the same rules.
- `FreshnessPolicy` sets maximum ages for availability, performance, and benchmark evidence,
  measured from `evaluated_at` (or the current UTC time, read once per operation). Evidence dated
  after `evaluated_at` plus `max_future_skew` is never used. Telemetry is not used for decisions,
  so no freshness rule applies to it.
- Stale and future-dated evidence is reported in `DecisionEvidence.freshness`. It is treated as
  missing, never as zero or as a pass, so it cannot satisfy `require_available`, a latency
  limit, a quality threshold, or `required_concurrency`.
- A profile that declares `unavailable` always excludes the deployment, whatever evidence has been
  recorded. The rejection names `profile.availability`, so recorded evidence cannot re-enable a
  deployment an operator has switched off.

The `reference` and `source` fields are labels supplied by the caller; the library does not
verify them. It cannot authenticate the caller either: it runs in-process and sees no identity.
Two controls limit who can influence selection:

- Set `RegistrySettings(evidence_admission=EvidenceAdmissionPolicy(...))` to vet every batch
  before storage. Example checks: an allowed `reference`, an allowed source for a deployment,
  or a signature the application verifies. The policy receives deep copies of the key and the
  batch. Returning `False` rejects the whole batch with `admission_denied`, and a non-boolean
  result raises `invalid_output`. Profile-declared evidence comes from the registrant, so it is
  not vetted.
- Expose `record_evidence` and `refresh` only to authenticated, authorized application
  components, and verify governance evidence independently where required.

### Outcome feedback

[Outcome feedback](guide/feedback.md) is stored by Feedback Manager, not in the registry. It can
only reorder deployments that already passed every hard constraint; it never makes a deployment
eligible. Each outcome carries the exact deployment key (including the version), the task,
`observed_at`, `confidence`, a caller-supplied `source` label, and the Feedback Manager record ID,
which `CandidateScore.feedback` reports for every score it influenced.

- History applies only to the same task and the exact key. It is excluded when dated after
  `evaluated_at` plus `max_future_skew`, or older than `HistoricalFeedback.max_age`. Below
  `min_samples` of summed confidence, it is ignored.
- Retracted, cancelled, and expired records are never loaded, and are skipped before the
  per-deployment limit so they cannot displace valid outcomes. Records whose type, category,
  target, source, payload, or timestamps are not a valid outcome for the queried key and task are
  skipped and counted, not repaired, and a deployment is read again with a larger limit so they
  cannot displace older valid outcomes either.
- A reused idempotency key returns the stored record only when every field except the
  observation time matches; anything else is a `conflict`. `FEEDBACK_TYPES` makes Feedback
  Manager reject malformed records and any redaction that adds, removes, or changes a payload
  field, with `feedback_rejected`. Every stored selection and outcome record is checked against
  the submission, envelope and payload, so a store that returns a different record is rejected
  too. Error messages never echo stored payloads.
- `load_history` is bounded by `max_records`, which counts every record read, valid or not.
  Queries are sized to the budget left, and the call fails with `limit_exceeded` rather than
  returning a partial snapshot as if it were complete.
- Pass a `TenantFeedbackManager` to isolate tenants. The tenant comes from the manager, never from
  a request; records from another tenant are never read, retracted, or ranked, and a store that
  returns them fails with `feedback_unavailable`.
- Store failures raise `feedback_unavailable`; they are never treated as empty history or as a
  recorded outcome. Recording a selection does not record a successful execution.
- Like evidence, `source` and `confidence` are caller labels. Expose `report_outcome` and
  `retract_outcome` only to trusted application components, and use Feedback Manager's
  redaction and lifecycle policies where records need further control.

### Bounded in-memory storage

The registry is in memory and per process by default. It is lost on restart and not shared
between processes. Evidence history per deployment is capped by
`RegistrySettings.max_evidence_records` (default 1,000); the oldest observations are evicted
first. `RegistrySettings.max_models` (default 10,000) caps the number of deployments; a
registration beyond it fails with `limit_exceeded`. Together these bound registry memory. Keep
high-volume raw telemetry in an external observability system, and record only the summarized
evidence needed for selection.

### Safe errors, logs, and explanations

The package emits no log records. `AGModelSelectError` carries a stable `ErrorCode` and a fixed
message that never includes input values or third-party exception text. Decision explanations,
checks, and rejections use enum codes and field names.

Decision evidence omits custom metadata, but it does contain:

- application-supplied identifiers;
- observed metric values;
- evidence references;
- the model reference itself, in `CandidateScore.model`.

Treat these as application data: redact them before logging or exporting them.

## Responsibilities that stay with the application

| Concern | Owner |
| --- | --- |
| Authentication and authorization of callers and of `record_evidence` | Application |
| Credentials and provider clients | Application or a secret manager |
| Provider health checks and availability measurements | Application or an observability system |
| Data classification and governance decisions | Application, which passes the results as requirements |
| Durable or shared registry state | Application |
| Invocation, retries, fallback, and rate limiting | Application or a model gateway |

## Explicit limitations

AGModelSelect is not a model gateway, a proxy, a sandbox, an authorization service, a telemetry
backend, or an execution runtime. It does not enforce concurrency at runtime. `required_concurrency`
only compares a workload against declared or observed capacity. A selected deployment can still
fail when it is called, so the application must handle provider errors itself.
