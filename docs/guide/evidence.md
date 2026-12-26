# External evidence

The application collects observations, then sends one `RecordEvidenceRequest` or a batch in
`RefreshRequest`. A refresh is an atomic append for one exact key, not a fetch or background task.
Every record includes a timezone-aware `observed_at` timestamp, normalized to UTC (naive timestamps
are rejected), and a reference naming its source. Use `get` to retrieve the history, ordered by
observation time with ties in ingestion order. The runtime does not deduplicate automatically.

## Retention

History is bounded per deployment by `RegistrySettings.max_evidence_records` (default 1,000).
When a batch would exceed the limit, the oldest observations are evicted, so a record that is
older than everything retained is dropped immediately. The receipt reports `appended`, `evicted`,
and `total`. A batch is validated completely before it is stored, so it is applied entirely or
not at all.

```python
runtime = AGModelSelect(RegistrySettings(max_evidence_records=200))
```

Retained evidence exists to support selection decisions. Keep high-volume raw telemetry in an
external observability system and submit summarized aggregates.

## Admission

To decide which observations may influence selection, configure an admission policy. It runs
once per batch, after validation and before storage, and receives detached copies:

```python
def trusted(request: EvidenceAdmissionRequest) -> bool:
    return all(item.reference in {"prod-metrics", "eval-lab"} for item in request.evidence)


runtime = AGModelSelect(
    RegistrySettings(evidence_admission=EvidenceAdmissionPolicy(id="trusted", check=trusted))
)
```

Returning `False` rejects the whole batch with `admission_denied`. Keep the policy trusted and
side-effect-free.

| Record | Purpose |
| --- | --- |
| `BenchmarkEvidence` | Named benchmark, optional task scope, score/scale, source kind, optional version and sample size |
| `PerformanceEvidence` | Mean/P50/P95 latency, TTFT, tokens/s, requests/s, or concurrency limit |
| `AvailabilityEvidence` | Available, degraded, unavailable, or unknown as observed externally |
| `TelemetryEvidence` | Actual cost/currency, token counts, latency, or TTFT for application calls |

For quality, set `LLMRequirements(benchmark=...)`. Benchmark scores come from the profile's
`benchmarks` and from recorded evidence, and compete under the same rules. A score without a
`task` is general and applies to every task; a score with a `task` applies only to that task and
outranks general scores for it. Scores for another task are ignored. Linear normalization maps
the explicitly supplied, higher-is-better scale to `[0, 1]`. Use different benchmark IDs for
different benchmarks or incompatible revisions. The runtime never averages unrelated scores.
After scope, it selects measured over estimated over declared, then the latest observation in that
tier. Same-time ties use the last ingested record, with recorded evidence after profile scores.

Performance evidence is resolved separately by metric. Known matching task data beats known
unscoped data, then source strength and time decide. Unknown entries cannot displace known
observations. Raw single-call telemetry is retained, but does not become P95 latency or quality
automatically; calculate and submit a named aggregate using your own statistical method. To rank
by whether executions succeeded, report them as [outcome feedback](feedback.md) instead.
Use `metric_sources` to require more trusted performance or benchmark evidence.

Availability resolves in this order. No probe invokes an LLM, so applications must submit fresh
observations as needed. See [extension](extending.md) for optional downstream integrations.

1. A profile that declares `unavailable` is always excluded, whatever evidence says. The rejection
   field is `profile.availability`, not `availability`, so you can tell the two apart. Use it as an
   operator switch; update the profile to re-enable the deployment. To let recorded evidence
   decide instead, declare `unknown` (the default).
2. Otherwise, the newest fresh observation decides.
3. If observations exist but none is fresh, availability is `unknown`; stale or future-dated
   evidence never becomes a current status.
4. Without observations, the profile declaration applies (unknown by default).

## Freshness

`SelectionConstraints(freshness=FreshnessPolicy(...))` sets independent maximum ages for
availability, performance, and benchmark evidence. A field left as `None` has no age limit. That
is the default, so evidence of any age stays usable unless the application opts in. Ages are
measured from `evaluated_at` on the request, or from the current UTC time, read once per
operation so every candidate sees the same clock. Pass `evaluated_at` for reproducible decisions.

| Status | Meaning |
| --- | --- |
| `fresh` | `observed_at` is no later than `evaluated_at + max_future_skew`, and its age is at most the maximum age (inclusive) |
| `stale` | Older than the maximum age |
| `future` | Later than `evaluated_at + max_future_skew` (default skew: zero); applies even without an age limit |
| `missing` | No observation for that input |

Only fresh evidence competes by the usual source and recency rules, so a stale record can never
override a fresher one. When no observation is fresh, the newest unusable observation sets the
reported status (the later one on equal timestamps). Because ages are positive and the skew is not
negative, stale evidence is always older than future-dated evidence, so `future` wins when both
exist. Stale and future-dated observations remain in history but are treated as missing, never as
zero:

- Stale or future-dated availability evidence makes availability `unknown`, unless the profile
  declares `unavailable`. With `require_available`, it is rejected with `stale_evidence` or
  `future_evidence`; otherwise it is `unknown_allowed`.
- With a maximum availability age set, an undated profile declaration of available or degraded
  also counts as unknown. A declared `unavailable` status always excludes the deployment.
- Stale or future performance and benchmark values become unknown metrics. Hard limits reject
  them with `stale_evidence` or `future_evidence`. Soft ranking follows `missing_metrics`.

Each `DecisionEvidence.freshness` entry reports the field, status, observation time, age, and
maximum age. The order is availability, then each performance metric, then the benchmark.
