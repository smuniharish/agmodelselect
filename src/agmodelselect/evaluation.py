"""Evaluate one deployment with ordered checks and supplied evidence."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from itertools import chain

from ._pricing import _estimate_cost
from .contracts import (
    CheckStatus,
    ConcurrencyCheck,
    ConcurrencySource,
    ConstraintCheck,
    CostStatus,
    DecisionEvidence,
    EvaluationOptions,
    EvidenceFreshness,
    FreshnessStatus,
    Metric,
    MetricValue,
    ModelEvaluationResult,
    PolicyRequest,
    RejectionCode,
    RejectionReason,
    UnknownContextPolicy,
)
from .discovery import _capability_matches, _filter_checks
from .errors import ErrorCode, failure
from .evidence import (
    AvailabilityEvidence,
    AvailabilityStatus,
    BenchmarkEvidence,
    EvidenceSource,
    PerformanceEvidence,
    PerformanceMetric,
    _Observation,
)
from .profile import DeploymentKind, Lifecycle
from .registry import _Entry

_SOURCE_PRIORITY = {
    EvidenceSource.UNKNOWN: 0,
    EvidenceSource.DECLARED: 1,
    EvidenceSource.ESTIMATED: 2,
    EvidenceSource.MEASURED: 3,
}
_UNUSABLE = {
    FreshnessStatus.STALE: RejectionCode.STALE_EVIDENCE,
    FreshnessStatus.FUTURE: RejectionCode.FUTURE_EVIDENCE,
}


def _evaluation_time(options: EvaluationOptions) -> datetime:
    return options.evaluated_at or datetime.now(UTC)


@dataclass(slots=True)
class _Checks:
    checks: list[ConstraintCheck] = field(default_factory=list)
    rejections: list[RejectionReason] = field(default_factory=list)

    def check(
        self,
        name: str,
        passes: bool,
        code: RejectionCode,
        *,
        allow_unknown: bool = False,
    ) -> None:
        if passes:
            status = CheckStatus.PASSED
        elif allow_unknown:
            status = CheckStatus.UNKNOWN_ALLOWED
        else:
            status = CheckStatus.REJECTED
            self.rejections.append(RejectionReason(code=code, field=name))
        self.checks.append(ConstraintCheck(field=name, status=status))


def _current[T: _Observation](
    name: str,
    items: Iterable[T],
    rank: Callable[[T], tuple[object, ...]],
    max_age: timedelta | None,
    now: datetime,
    skew: timedelta,
) -> tuple[T | None, EvidenceFreshness]:
    # Only fresh observations compete. Without one, the newest unusable observation (the later
    # one on equal timestamps) explains the missing value with its own state.
    best: T | None = None
    unusable: tuple[T, FreshnessStatus] | None = None
    for item in items:
        if item.observed_at > now + skew:
            status = FreshnessStatus.FUTURE
        elif max_age is not None and now - item.observed_at > max_age:
            status = FreshnessStatus.STALE
        else:
            if best is None or rank(item) >= rank(best):
                best = item
            continue
        if unusable is None or item.observed_at >= unusable[0].observed_at:
            unusable = item, status
    shown, status = best, FreshnessStatus.FRESH
    if best is None:
        shown, status = unusable or (None, FreshnessStatus.MISSING)
    return best, EvidenceFreshness(
        field=name,
        status=status,
        observed_at=shown.observed_at if shown is not None else None,
        age=now - shown.observed_at if shown is not None else None,
        max_age=max_age,
    )


def _missing_code(freshness: EvidenceFreshness | None) -> RejectionCode:
    if freshness is None:
        return RejectionCode.UNKNOWN_METRIC
    return _UNUSABLE.get(freshness.status, RejectionCode.UNKNOWN_METRIC)


def _performance_rank(item: PerformanceEvidence) -> tuple[object, ...]:
    # Scope outranks source strength, then recency; ingestion order breaks exact ties.
    return (
        item.value is not None,
        item.task is not None,
        _SOURCE_PRIORITY[item.source],
        item.observed_at,
    )


def _performance(
    entry: _Entry, options: EvaluationOptions, now: datetime
) -> tuple[
    dict[PerformanceMetric, PerformanceEvidence], dict[PerformanceMetric, EvidenceFreshness]
]:
    grouped: dict[PerformanceMetric, list[PerformanceEvidence]] = {}
    for item in chain(entry.record.profile.performance, entry.history):
        if not isinstance(item, PerformanceEvidence):
            continue
        if item.task is not None and item.task != options.task:
            continue
        if (
            item.source != EvidenceSource.UNKNOWN
            and item.source not in options.constraints.metric_sources
        ):
            continue
        grouped.setdefault(item.metric, []).append(item)
    policy = options.constraints.freshness
    best: dict[PerformanceMetric, PerformanceEvidence] = {}
    freshness: dict[PerformanceMetric, EvidenceFreshness] = {}
    for metric in PerformanceMetric:
        if metric in grouped:
            item, freshness[metric] = _current(
                f"performance.{metric}",
                grouped[metric],
                _performance_rank,
                policy.max_performance_age,
                now,
                policy.max_future_skew,
            )
            if item is not None:
                best[metric] = item
    return best, freshness


def _benchmark(
    entry: _Entry, options: EvaluationOptions, now: datetime
) -> tuple[BenchmarkEvidence | None, EvidenceFreshness | None]:
    identifier = options.requirements.benchmark
    if identifier is None:
        return None, None
    policy = options.constraints.freshness
    # A score for the requested task outranks a general one, then source strength and recency.
    return _current(
        f"benchmark.{identifier}",
        (
            item
            for item in chain(entry.record.profile.benchmarks, entry.history)
            if isinstance(item, BenchmarkEvidence)
            and item.benchmark == identifier
            and (item.task is None or item.task == options.task)
            and item.source in options.constraints.metric_sources
        ),
        lambda item: (item.task is not None, _SOURCE_PRIORITY[item.source], item.observed_at),
        policy.max_benchmark_age,
        now,
        policy.max_future_skew,
    )


def _availability(
    entry: _Entry, options: EvaluationOptions, now: datetime
) -> tuple[AvailabilityStatus, AvailabilityEvidence | None, EvidenceFreshness]:
    policy = options.constraints.freshness
    latest, freshness = _current(
        "availability",
        (item for item in entry.history if isinstance(item, AvailabilityEvidence)),
        lambda item: (item.observed_at,),
        policy.max_availability_age,
        now,
        policy.max_future_skew,
    )
    # Precedence: a declared UNAVAILABLE always excludes the deployment; otherwise the newest
    # fresh observation wins; stale or future-only evidence is unknown, never a current status;
    # without evidence the declaration applies, but cannot prove availability under an age limit.
    declared = entry.record.profile.availability
    if declared == AvailabilityStatus.UNAVAILABLE:
        return declared, None, freshness
    if latest is not None:
        return latest.status, latest, freshness
    if freshness.status != FreshnessStatus.MISSING:
        return AvailabilityStatus.UNKNOWN, None, freshness
    if policy.max_availability_age is not None and declared in {
        AvailabilityStatus.AVAILABLE,
        AvailabilityStatus.DEGRADED,
    }:
        declared = AvailabilityStatus.UNKNOWN
    return declared, None, freshness


def _concurrency(
    entry: _Entry,
    options: EvaluationOptions,
    performance: dict[PerformanceMetric, PerformanceEvidence],
    freshness: EvidenceFreshness | None,
    checks: _Checks,
) -> ConcurrencyCheck | None:
    required = options.requirements.required_concurrency
    if required is None:
        return None
    declared = entry.record.profile.limits.max_concurrency
    observed = performance.get(PerformanceMetric.CONCURRENCY_LIMIT)
    capacity: int | None = None
    source = ConcurrencySource.UNKNOWN
    if declared is not None:
        capacity, source = declared, ConcurrencySource.DEPLOYMENT_LIMIT
    elif observed is not None and observed.value is not None:
        capacity, source = int(observed.value), ConcurrencySource.PERFORMANCE_EVIDENCE
    checks.check(
        "required_concurrency",
        capacity is not None and capacity >= required,
        _missing_code(freshness) if capacity is None else RejectionCode.METRIC_LIMIT,
    )
    return ConcurrencyCheck(
        required=required, capacity=capacity, source=source, status=checks.checks[-1].status
    )


def _context_checks(entry: _Entry, options: EvaluationOptions, checks: _Checks) -> None:
    profile, requirements = entry.record.profile, options.requirements
    tokens = requirements.tokens
    context_minimum = max(
        requirements.minimum_context_window or 0, tokens.context_tokens if tokens else 0
    )
    allow_unknown = options.constraints.unknown_context == UnknownContextPolicy.ALLOW
    for name, actual, needed in (
        ("context_window", profile.context_window, context_minimum),
        ("max_output_tokens", profile.max_output_tokens, tokens.output_tokens if tokens else 0),
    ):
        if needed:
            checks.check(
                name,
                actual is not None and actual >= needed,
                RejectionCode.UNKNOWN_METRIC if actual is None else RejectionCode.METRIC_LIMIT,
                allow_unknown=allow_unknown and actual is None,
            )


def _generation_checks(entry: _Entry, options: EvaluationOptions, checks: _Checks) -> None:
    profile, requirements = entry.record.profile, options.requirements
    settings, bounds = profile.generation, requirements.generation
    if bounds.reasoning_effort is not None:
        effort = settings.reasoning_effort
        checks.check(
            "generation.reasoning_effort",
            effort is not None and bounds.reasoning_effort.contains(effort),
            RejectionCode.UNKNOWN_METRIC if effort is None else RejectionCode.METRIC_LIMIT,
        )
    for name, limit, actual in (
        (
            "reasoning_budget_tokens",
            bounds.reasoning_budget_tokens,
            settings.reasoning_budget_tokens,
        ),
        ("temperature", bounds.temperature, settings.temperature),
        ("top_p", bounds.top_p, settings.top_p),
        ("top_k", bounds.top_k, settings.top_k),
        ("frequency_penalty", bounds.frequency_penalty, settings.frequency_penalty),
        ("presence_penalty", bounds.presence_penalty, settings.presence_penalty),
    ):
        if limit is not None:
            checks.check(
                f"generation.{name}",
                actual is not None and limit.contains(actual),
                RejectionCode.UNKNOWN_METRIC if actual is None else RejectionCode.METRIC_LIMIT,
            )
    if bounds.seed_required:
        checks.check("generation.seed", settings.seed is not None, RejectionCode.UNKNOWN_METRIC)
    cutoff = requirements.min_knowledge_cutoff
    if cutoff is not None:
        actual_cutoff = profile.knowledge_cutoff
        checks.check(
            "knowledge_cutoff",
            actual_cutoff is not None and actual_cutoff >= cutoff,
            RejectionCode.UNKNOWN_METRIC if actual_cutoff is None else RejectionCode.METRIC_LIMIT,
        )


def _governance_checks(entry: _Entry, options: EvaluationOptions, checks: _Checks) -> None:
    profile, limits = entry.record.profile, options.constraints
    deployment = profile.limits
    classification = options.requirements.data_classification
    for name, configured, passes in (
        (
            "allowed_model_ids",
            bool(limits.allowed_model_ids),
            profile.model_id in limits.allowed_model_ids,
        ),
        (
            "denied_model_ids",
            bool(limits.denied_model_ids),
            profile.model_id not in limits.denied_model_ids,
        ),
        (
            "approved_versions",
            bool(limits.approved_versions),
            profile.version in limits.approved_versions,
        ),
        (
            "allowed_data_classifications",
            bool(limits.allowed_data_classifications),
            classification in limits.allowed_data_classifications,
        ),
        (
            "deployment_data_classification",
            classification is not None,
            classification in deployment.allowed_data_classifications,
        ),
        (
            "required_location",
            limits.required_location is not None,
            deployment.location == limits.required_location,
        ),
        (
            "local_or_on_premises",
            limits.local_or_on_premises,
            deployment.deployment_kind in {DeploymentKind.LOCAL, DeploymentKind.ON_PREMISES},
        ),
    ):
        if configured:
            checks.check(name, passes, RejectionCode.GOVERNANCE)


def _evaluate(entry: _Entry, options: EvaluationOptions, now: datetime) -> ModelEvaluationResult:
    profile, requirements, limits = entry.record.profile, options.requirements, options.constraints
    checks = _Checks()
    availability, observed, availability_freshness = _availability(entry, options, now)
    checks.check(
        "lifecycle", entry.record.lifecycle == Lifecycle.REGISTERED, RejectionCode.UNAVAILABLE
    )
    # A declared exclusion is reported against the profile so it is not mistaken for evidence.
    declared_off = profile.availability == AvailabilityStatus.UNAVAILABLE
    checks.check(
        "profile.availability" if declared_off else "availability",
        availability == AvailabilityStatus.AVAILABLE
        if limits.require_available
        else availability in {AvailabilityStatus.AVAILABLE, AvailabilityStatus.DEGRADED},
        _UNUSABLE.get(availability_freshness.status, RejectionCode.UNAVAILABLE)
        if availability == AvailabilityStatus.UNKNOWN
        else RejectionCode.UNAVAILABLE,
        allow_unknown=not limits.require_available and availability == AvailabilityStatus.UNKNOWN,
    )
    for name, passes, code in _filter_checks(entry.record, options.filters):
        checks.check(name, passes, code)
    capabilities = _capability_matches(profile, requirements)
    for item in capabilities:
        if item.id in requirements.capabilities:
            checks.check(f"capabilities.{item.id}", item.matched, RejectionCode.CAPABILITY)
    if requirements.modalities.inputs or requirements.modalities.outputs:
        checks.check(
            "modalities", profile.modalities.covers(requirements.modalities), RejectionCode.MODALITY
        )
    _context_checks(entry, options, checks)
    _generation_checks(entry, options, checks)
    performance, performance_freshness = _performance(entry, options, now)
    concurrency = _concurrency(
        entry,
        options,
        performance,
        performance_freshness.get(PerformanceMetric.CONCURRENCY_LIMIT),
        checks,
    )
    tokens = requirements.tokens
    # Evaluation times are normalized to UTC, so this is the evaluation's UTC date.
    cost_status, estimate = _estimate_cost(
        profile.pricing, tokens, limits.cost_currency, now.date()
    )
    if limits.max_estimated_cost is not None:
        checks.check(
            "max_estimated_cost",
            estimate is not None and estimate.total <= limits.max_estimated_cost,
            RejectionCode.CURRENCY
            if cost_status == CostStatus.CURRENCY_MISMATCH
            else RejectionCode.UNKNOWN_METRIC
            if estimate is None
            else RejectionCode.METRIC_LIMIT,
        )
    latency = performance.get(PerformanceMetric.P95_LATENCY_MS)
    latency_value = latency.value if latency is not None else None
    if limits.max_latency_ms is not None:
        checks.check(
            "max_latency_ms",
            latency_value is not None and latency_value <= limits.max_latency_ms,
            _missing_code(performance_freshness.get(PerformanceMetric.P95_LATENCY_MS))
            if latency_value is None
            else RejectionCode.METRIC_LIMIT,
        )
    _governance_checks(entry, options, checks)
    benchmark, benchmark_freshness = _benchmark(entry, options, now)
    quality = benchmark.normalized_score if benchmark is not None else None
    if limits.min_quality is not None:
        checks.check(
            "min_quality",
            quality is not None and quality >= limits.min_quality,
            _missing_code(benchmark_freshness) if quality is None else RejectionCode.METRIC_LIMIT,
        )
    throughput = performance.get(PerformanceMetric.TOKENS_PER_SECOND)
    metrics = tuple(
        MetricValue(metric=metric, value=value)
        for metric, value in (
            (Metric.QUALITY, quality),
            (Metric.COST, estimate.total if estimate is not None else None),
            (Metric.LATENCY, latency_value),
            (Metric.CONTEXT, profile.context_window),
            (Metric.THROUGHPUT, throughput.value if throughput is not None else None),
        )
        if value is not None
    )
    evidence = DecisionEvidence(
        metrics=metrics,
        unknown_metrics=frozenset(Metric) - {item.metric for item in metrics},
        capabilities=capabilities,
        matched_preferred_capabilities=frozenset(
            item.id
            for item in capabilities
            if item.matched and item.id in requirements.preferred_capabilities
        ),
        availability=availability,
        availability_evidence=observed.model_copy(update={"metadata": {}})
        if observed is not None
        else None,
        cost_status=cost_status,
        estimated_cost=estimate,
        context_tokens=tokens.context_tokens if tokens else None,
        context_window=profile.context_window,
        requested_output_tokens=tokens.output_tokens if tokens else None,
        max_output_tokens=profile.max_output_tokens,
        generation=profile.generation,
        knowledge_cutoff=profile.knowledge_cutoff,
        concurrency=concurrency,
        benchmark=benchmark.model_copy(update={"metadata": {}}) if benchmark is not None else None,
        performance=tuple(
            performance[metric].model_copy(update={"metadata": {}})
            for metric in PerformanceMetric
            if metric in performance
        ),
        freshness=(
            availability_freshness,
            *performance_freshness.values(),
            *((benchmark_freshness,) if benchmark_freshness is not None else ()),
        ),
    )
    policy = options.custom_policy
    if policy is not None and not checks.rejections:
        outcome = policy.check(
            PolicyRequest(
                profile=profile.model_copy(deep=True),
                lifecycle=entry.record.lifecycle,
                task=options.task,
                requirements=requirements,
                constraints=limits,
                evidence=evidence.model_copy(deep=True),
            )
        )
        if not isinstance(outcome, bool):
            raise failure(ErrorCode.INVALID_OUTPUT, "Custom policy must return a boolean")
        checks.check(f"policy.{policy.id}", outcome, RejectionCode.CUSTOM_POLICY)
    return ModelEvaluationResult(
        key=profile.key,
        evaluated_at=now,
        evidence=evidence,
        checks=tuple(checks.checks),
        rejections=tuple(checks.rejections),
        eligible=not checks.rejections,
    )
