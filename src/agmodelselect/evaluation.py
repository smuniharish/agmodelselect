"""Evaluate one deployment with ordered checks and supplied evidence."""

from dataclasses import dataclass, field
from itertools import chain

from ._pricing import _estimate_cost
from .contracts import (
    CheckStatus,
    ConstraintCheck,
    CostStatus,
    DecisionEvidence,
    EvaluationOptions,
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
)
from .profile import DeploymentKind, Lifecycle
from .registry import _Entry

_SOURCE_PRIORITY = {
    EvidenceSource.UNKNOWN: 0,
    EvidenceSource.DECLARED: 1,
    EvidenceSource.ESTIMATED: 2,
    EvidenceSource.MEASURED: 3,
}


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


def _performance(
    entry: _Entry, options: EvaluationOptions
) -> dict[PerformanceMetric, PerformanceEvidence]:
    # Scope outranks source strength, then recency; ingestion order breaks exact ties.
    best: dict[PerformanceMetric, PerformanceEvidence] = {}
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
        prior = best.get(item.metric)
        if prior is None or (
            item.value is not None,
            item.task is not None,
            _SOURCE_PRIORITY[item.source],
            item.observed_at,
        ) >= (
            prior.value is not None,
            prior.task is not None,
            _SOURCE_PRIORITY[prior.source],
            prior.observed_at,
        ):
            best[item.metric] = item
    return best


def _benchmark(entry: _Entry, options: EvaluationOptions) -> BenchmarkEvidence | None:
    identifier = options.requirements.benchmark
    if identifier is None:
        return None
    best: BenchmarkEvidence | None = None
    for item in entry.history:
        if (
            isinstance(item, BenchmarkEvidence)
            and item.benchmark == identifier
            and item.task == options.task
            and item.source in options.constraints.metric_sources
            and (
                best is None
                or (_SOURCE_PRIORITY[item.source], item.observed_at)
                >= (_SOURCE_PRIORITY[best.source], best.observed_at)
            )
        ):
            best = item
    return best


def _availability(entry: _Entry) -> AvailabilityEvidence | None:
    best: AvailabilityEvidence | None = None
    for item in entry.history:
        if isinstance(item, AvailabilityEvidence) and (
            best is None or item.observed_at >= best.observed_at
        ):
            best = item
    return best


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


def _evaluate(entry: _Entry, options: EvaluationOptions) -> ModelEvaluationResult:
    profile, requirements, limits = entry.record.profile, options.requirements, options.constraints
    checks = _Checks()
    observed = _availability(entry)
    availability = observed.status if observed is not None else profile.availability
    checks.check(
        "lifecycle", entry.record.lifecycle == Lifecycle.REGISTERED, RejectionCode.UNAVAILABLE
    )
    checks.check(
        "availability",
        availability == AvailabilityStatus.AVAILABLE
        if limits.require_available
        else availability in {AvailabilityStatus.AVAILABLE, AvailabilityStatus.DEGRADED},
        RejectionCode.UNAVAILABLE,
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
    tokens = requirements.tokens
    cost_status, estimate = _estimate_cost(profile.pricing, tokens, limits.cost_currency)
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
    performance = _performance(entry, options)
    latency = performance.get(PerformanceMetric.P95_LATENCY_MS)
    latency_value = latency.value if latency is not None else None
    if limits.max_latency_ms is not None:
        checks.check(
            "max_latency_ms",
            latency_value is not None and latency_value <= limits.max_latency_ms,
            RejectionCode.UNKNOWN_METRIC if latency_value is None else RejectionCode.METRIC_LIMIT,
        )
    _governance_checks(entry, options, checks)
    benchmark = _benchmark(entry, options)
    quality = benchmark.normalized_score if benchmark is not None else None
    if limits.min_quality is not None:
        checks.check(
            "min_quality",
            quality is not None and quality >= limits.min_quality,
            RejectionCode.UNKNOWN_METRIC if quality is None else RejectionCode.METRIC_LIMIT,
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
        benchmark=benchmark.model_copy(update={"metadata": {}}) if benchmark is not None else None,
        performance=tuple(
            performance[metric].model_copy(update={"metadata": {}})
            for metric in PerformanceMetric
            if metric in performance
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
        evidence=evidence,
        checks=tuple(checks.checks),
        rejections=tuple(checks.rejections),
        eligible=not checks.rejections,
    )
