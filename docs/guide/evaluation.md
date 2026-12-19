# Evaluation: capacity and cost

Use `evaluate(ModelEvaluationRequest(key=..., ...))` to see checks and evidence for a single
deployment. Discovery and selection use the same evaluator.

## Context and output

With `TokenEstimate`, context occupancy is:

```text
input_tokens + reserved_system_tokens + output_tokens + safety_margin_tokens
```

The context window must cover both this total and `minimum_context_window`, if set. Output is
independently checked against `max_output_tokens`. Cached input is still part of context. Exact
capacity is allowed. A required unknown bound rejects by default; `unknown_context="allow"`
records `unknown_allowed` for that bound, but never overrides a known capacity violation.

## Concurrency

Set `LLMRequirements(required_concurrency=N)`, a positive integer, to require a deployment that
can serve `N` concurrent requests. This is an eligibility check only; AGModelSelect never queues
or throttles calls.

Capacity comes from the profile's `DeploymentLimits.max_concurrency` when it is set. Otherwise, it
comes from the best fresh `concurrency_limit` performance evidence that matches the task and is
admitted by `metric_sources`. The deployment limit always takes precedence over evidence.

| Capacity | Result |
| --- | --- |
| At least `required_concurrency` | `passed` |
| Below `required_concurrency` | `failed`, with rejection `metric_limit` |
| Unknown | `failed`, with rejection `unknown_metric`, or `stale_evidence` / `future_evidence` when only unusable evidence exists |

Unknown capacity is never treated as unlimited or as zero. Every rejection uses the field
`required_concurrency`. `DecisionEvidence.concurrency` reports the requested value, the capacity,
its source (`deployment_limit`, `performance_evidence`, or `unknown`), and the check status.

## Pricing

Supply a currency, token unit, rate-card source, and effective date in `PricingProfile`. The
runtime uses the current supplied profile; it does not fetch, convert, or schedule price updates.
Set the request currency with `SelectionConstraints(cost_currency="USD")`.

For each used segment, multiply token count by the corresponding Decimal rate and divide by the
unit size (1 or 1,000,000). Regular input includes reserved system tokens but excludes cached
input. The other segments are cached input and output. Sum the segments to get the estimate.
Safety margin reserves context only and is not billed.

```text
regular = (input + reserved_system - cached_input) * input_rate / unit_size
cached  = cached_input * cached_rate / unit_size
output  = expected_output * output_rate / unit_size
total   = regular + cached + output
```

An omitted rate only blocks estimation when that segment uses tokens. A zero rate is an explicit
price. Missing estimates, missing rates, or another currency cannot satisfy a hard budget.
Non-token billing, taxes, and discounts are not guessed. If a deployment bills differently, leave
uncomparable prices out of token ranking and enforce the application's own policy.
