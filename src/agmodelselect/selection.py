"""Rank eligible candidates and plan compatible, bounded alternatives."""

from collections.abc import Iterable
from dataclasses import dataclass

from .contracts import (
    CandidateScore,
    ExecutionPlan,
    ExecutionTarget,
    Metric,
    MissingMetricPolicy,
    ModelEvaluationResult,
    ModelSelectionRequest,
    ModelSelectionResult,
    RejectionCode,
    RejectionReason,
    SoftPreferences,
    Strategy,
    _key_order,
)
from .errors import ErrorCode, failure
from .evaluation import MetricEvaluator, evaluate
from .registry import _Entry

_WEIGHTS = {
    Strategy.QUALITY: SoftPreferences(quality=1),
    Strategy.COST: SoftPreferences(cost=1),
    Strategy.LATENCY: SoftPreferences(latency=1),
    Strategy.BALANCED: SoftPreferences(quality=1, cost=1, latency=1),
    Strategy.CAPABILITY: SoftPreferences(capabilities=1),
}


@dataclass(frozen=True, slots=True)
class _Candidate:
    entry: _Entry
    evaluation: ModelEvaluationResult
    values: dict[Metric, float]


def _target(entry: _Entry) -> ExecutionTarget:
    return ExecutionTarget(key=entry.model.descriptor.key, revision=entry.stored.revision)


def _plan(
    winner: _Candidate, alternatives: Iterable[_Candidate], limit: int
) -> ExecutionPlan | None:
    if not winner.entry.executable:
        return None
    descriptor = winner.entry.model.descriptor
    matches: list[ExecutionTarget] = []
    for candidate in alternatives:
        if len(matches) == limit:
            break
        other = candidate.entry.model.descriptor
        if candidate.entry.executable and descriptor.category == other.category:
            matches.append(_target(candidate.entry))
    return ExecutionPlan(primary=_target(winner.entry), alternatives=tuple(matches))


def _ranking(
    candidates: list[_Candidate], request: ModelSelectionRequest, weights: SoftPreferences
) -> list[tuple[_Candidate, float | None, float]]:
    limits: dict[Metric, tuple[float, float]] = {}
    metric_weights = {key: getattr(weights, key.value) for key in Metric}
    scale = max(weights.capabilities, *metric_weights.values())
    for metric, weight in metric_weights.items():
        if weight:
            known = [row.values[metric] for row in candidates if metric in row.values]
            if known:
                limits[metric] = (min(known), max(known))
    optional_count = len(request.requirements.filters.capabilities.optional)
    ranked: list[tuple[_Candidate, float | None, float]] = []
    for candidate in candidates:
        numerator = denominator = known_weight = 0.0
        for metric, weight in metric_weights.items():
            if not weight:
                continue
            weight /= scale
            if metric in candidate.values:
                lower, upper = limits[metric]
                if upper == lower:
                    value = 1.0
                elif metric == Metric.QUALITY:
                    value = (candidate.values[metric] - lower) / (upper - lower)
                else:
                    value = (upper - candidate.values[metric]) / (upper - lower)
                numerator += weight * value
                denominator += weight
                known_weight += weight
            elif request.policy.missing_metrics != MissingMetricPolicy.IGNORE:
                denominator += weight
        if optional_count and weights.capabilities:
            weight = weights.capabilities / scale
            numerator += (
                weight
                * len(candidate.evaluation.evidence.matched_optional_capabilities)
                / optional_count
            )
            denominator += weight
            known_weight += weight
        score = min(1.0, numerator / denominator) if denominator and known_weight else None
        ranked.append((candidate, score, known_weight))
    return sorted(
        ranked,
        key=lambda row: (
            -(row[1] if row[1] is not None else -1),
            -row[2] if request.policy.missing_metrics == MissingMetricPolicy.LAST else 0,
            _key_order(row[0].entry.model.descriptor.key),
        ),
    )


def select(
    entries: tuple[_Entry, ...], request: ModelSelectionRequest, evaluator: MetricEvaluator | None
) -> ModelSelectionResult:
    """Evaluate, rank, and plan fallbacks for registry entries."""
    if len(entries) > request.candidate_limit:
        raise failure(ErrorCode.LIMIT_EXCEEDED, "Selection candidate limit exceeded")
    strategy = request.policy.strategy
    weights = request.policy.weights or _WEIGHTS[strategy]
    eligible: list[_Candidate] = []
    rejected: list[ModelEvaluationResult] = []
    for entry in sorted(entries, key=lambda row: _key_order(row.model.descriptor.key)):
        result = evaluate(entry, request.requirements, evaluator)
        if result.eligible and request.policy.missing_metrics == MissingMetricPolicy.REJECT:
            missing = tuple(
                RejectionReason(code=RejectionCode.UNKNOWN_METRIC, field=metric)
                for metric in Metric
                if metric in result.evidence.unknown_metrics and getattr(weights, metric.value)
            )
            if missing:
                result = result.model_copy(update={"rejections": missing, "eligible": False})
        if result.eligible:
            values = {item.metric: item.value for item in result.evidence.metrics}
            eligible.append(_Candidate(entry, result, values))
        else:
            rejected.append(result)
    ranked = _ranking(eligible, request, weights)
    scores = tuple(
        CandidateScore(evaluation=candidate.evaluation, score=score, rank=rank)
        for rank, (candidate, score, _) in enumerate(ranked, 1)
    )
    if not scores:
        return ModelSelectionResult(
            selected=None,
            alternatives=(),
            rejected=tuple(rejected),
            plan=None,
            strategy=strategy,
            explanation="No model satisfied the requested requirements and policy.",
        )
    return ModelSelectionResult(
        selected=scores[0],
        alternatives=scores[1:],
        rejected=tuple(rejected),
        plan=_plan(ranked[0][0], (row[0] for row in ranked[1:]), request.fallback.max_alternatives),
        strategy=strategy,
        explanation=(
            f"Ranked {len(scores)} eligible model(s) by {strategy.value}; "
            f"missing metrics: {request.policy.missing_metrics.value}; "
            "remaining ties use exact model ID and version."
        ),
    )
