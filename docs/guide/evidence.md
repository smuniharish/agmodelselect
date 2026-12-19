# External evidence and feedback

The application collects observations, then sends one `RecordEvidenceRequest` or a batch in
`RefreshRequest`. A refresh is an atomic append for one exact key, not a fetch or background task.
Every record includes a timezone-aware timestamp and a reference naming its source. Use `get` to
retrieve the append history. The runtime does not deduplicate automatically.

| Record | Purpose |
| --- | --- |
| `BenchmarkEvidence` | Named task benchmark, score/scale, source kind, optional version and sample size |
| `PerformanceEvidence` | Mean/P50/P95 latency, TTFT, tokens/s, requests/s, or concurrency limit |
| `AvailabilityEvidence` | Available, degraded, unavailable, or unknown as observed externally |
| `TelemetryEvidence` | Actual cost/currency, token counts, latency, or TTFT for application calls |
| `FeedbackEvidence` | User rating or application evaluation outcome |

For quality, supply both `task` and `LLMRequirements(benchmark=...)`. Only matching records can
contribute; linear normalization maps the explicitly supplied, higher-is-better scale to `[0, 1]`.
Use different benchmark IDs for different benchmarks or incompatible revisions. The runtime
never averages unrelated scores. It selects measured over estimated over declared, then the
latest observation in that tier. Same-time ties use the last ingested record.

Performance evidence is resolved separately by metric. Known matching task data beats known
unscoped data, then source strength and time decide. Unknown entries cannot displace known
observations. Raw single-call telemetry and feedback are retained, but do not become P95 latency or
quality automatically; calculate and submit a named aggregate using your own statistical method.
Use `metric_sources` to require more trusted performance or benchmark evidence.

Availability uses the latest supplied status, falling back to the profile declaration
(unknown by default). No probe invokes an LLM. Applications must submit fresh observations as
needed. See [extension](extending.md) for optional downstream integrations.
