# Evaluation: capacity, configuration, and cost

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

## Generation settings

A registered object is usually already configured: an SDK client or framework model created with a
reasoning effort, thinking budget, temperature, or sampling settings. Record that configuration in
`LLMProfile.generation`, and register differently configured clients of the same model as separate
deployments (`deployment="extract"`, `deployment="analyse"`). AGModelSelect never sends these
settings; it uses them to pick the deployment whose configuration suits the task.

| Setting | OpenAI | Anthropic | Gemini |
| --- | --- | --- | --- |
| `reasoning_effort` | `reasoning.effort` | `output_config.effort` | `thinking_level` |
| `reasoning_budget_tokens` | | `thinking.budget_tokens` | `thinking_budget` |
| `temperature` (0 to 2) | `temperature` | `temperature` (0 to 1) | `temperature` |
| `top_p` (0 to 1) | `top_p` | `top_p` | `top_p` |
| `top_k` | | `top_k` | `top_k` |
| `frequency_penalty`, `presence_penalty` (-2 to 2) | Chat Completions | | `frequency_penalty`, `presence_penalty` |
| `seed` | Chat Completions | | `seed` |

`ReasoningEffort` is one ordered scale, `none` < `minimal` < `low` < `medium` < `high` < `xhigh`
< `max`; each provider and model accepts its own subset. Leave a setting `None` when the client
does not send it, including when the model does not accept it. Several current models reject
explicit sampling settings, so an unset value is common and is reported as unknown, never as a
default.

Bound the settings a task needs with `LLMRequirements(generation=GenerationRequirements(...))`:

```python
from agmodelselect import EffortBounds, GenerationRequirements, LLMRequirements, ParameterBounds

extraction = LLMRequirements(
    generation=GenerationRequirements(
        temperature=ParameterBounds(maximum=0.2),
        seed_required=True,
    )
)
analysis = LLMRequirements(
    generation=GenerationRequirements(reasoning_effort=EffortBounds(minimum="high"))
)
```

Bounds are inclusive. A configured value outside them is rejected with `metric_limit`, and an
unset value with `unknown_metric`, both on the field `generation.<setting>`. `seed_required`
keeps only deployments that send a fixed seed. `DecisionEvidence.generation` reports the
configuration each decision used.

`LLMRequirements(min_knowledge_cutoff=...)` works the same way for the profile's
`knowledge_cutoff`: an earlier date is rejected with `metric_limit`, and a missing date with
`unknown_metric`.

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
| Below `required_concurrency` | `rejected`, with rejection `metric_limit` |
| Unknown | `rejected`, with rejection `unknown_metric`, or `stale_evidence` / `future_evidence` when only unusable evidence exists |

Unknown capacity is never treated as unlimited or as zero. Every rejection uses the field
`required_concurrency`. `DecisionEvidence.concurrency` reports the requested value, the capacity,
its source (`deployment_limit`, `performance_evidence`, or `unknown`), and the check status.

## Pricing

Supply a currency, token unit, rate-card source, and effective date in `PricingProfile`. The
runtime uses the current supplied profile; it does not fetch, convert, or schedule price updates.
Set the request currency with `SelectionConstraints(cost_currency="USD")`.

Rates apply from the start of `effective_date` in UTC, compared with the UTC date of
`evaluated_at`, so every candidate in one request is judged on the same date. Before that date
the cost is unknown (`CostStatus.pricing_not_effective`): it cannot satisfy a cost limit, gives
no estimate, and ranks under `missing_metrics` like any unknown cost. A timezone-aware
`evaluated_at` is converted to UTC first, so `2026-06-01T01:00+05:30` is still 31 May.

AGModelSelect does not decide when a rate card is too old; the application owns keeping prices
current. `CostEstimate.effective_date` reports the date of the rates used, so outdated pricing can
be detected and replaced with `update`.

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
