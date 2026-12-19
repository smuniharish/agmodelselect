"""Rank eligible candidates by known evidence and deterministic deployment keys."""

from dataclasses import dataclass
from decimal import Context, Decimal, localcontext

from .contracts import (
    CandidateScore,
    CheckStatus,
    ConstraintCheck,
    Metric,
    MissingMetricPolicy,
    ModelEvaluationResult,
    ModelSelectionRequest,
    ModelSelectionResult,
    RejectionCode,
    RejectionReason,
    ScoreContribution,
    SoftPreferences,
    Strategy,
)
from .errors import ErrorCode, failure
from .evaluation import _evaluate, _evaluation_time
from .profile import _key_order
from .registry import _Entry

_WEIGHTS = {
    Strategy.QUALITY_FIRST: SoftPreferences(quality=1),
    Strategy.COST_FIRST: SoftPreferences(cost=1),
    Strategy.LATENCY_FIRST: SoftPreferences(latency=1),
    Strategy.BALANCED: SoftPreferences(quality=1, cost=1, latency=1),
    Strategy.CAPABILITY_FIRST: SoftPreferences(capabilities=1),
}
_LOWER_IS_BETTER = {Metric.COST, Metric.LATENCY}


@dataclass(frozen=True, slots=True)
class _Candidate:
    entry: _Entry
    evaluation: ModelEvaluationResult
    values: dict[Metric, Decimal]


@dataclass(frozen=True, slots=True)
class _Rank:
    candidate: _Candidate
    score: Decimal | None
    known_weight: Decimal
    contributions: tuple[ScoreContribution, ...]


def _ranking(
    candidates: list[_Candidate], request: ModelSelectionRequest, weights: SoftPreferences
) -> list[_Rank]:
    limits: dict[Metric, tuple[Decimal, Decimal]] = {}
    metric_weights = {key: Decimal(str(getattr(weights, key.value))) for key in Metric}
    capability_weight = Decimal(str(weights.capabilities))
    scale = max(capability_weight, *metric_weights.values())
    for metric, weight in metric_weights.items():
        if weight:
            known = [row.values[metric] for row in candidates if metric in row.values]
            if known:
                limits[metric] = (min(known), max(known))
    preferred_count = len(request.requirements.preferred_capabilities)
    ranked: list[_Rank] = []
    with localcontext(Context(prec=50)):
        weights_by_metric = {metric: metric_weights[metric] / scale for metric in limits}
        relative_capability_weight = capability_weight / scale
        for candidate in candidates:
            components: list[tuple[str, Decimal, Decimal]] = []
            for metric, (lower, upper) in limits.items():
                if metric in candidate.values:
                    value = candidate.values[metric]
                    distance = upper - value if metric in _LOWER_IS_BETTER else value - lower
                    utility = Decimal(1) if upper == lower else distance / (upper - lower)
                    components.append((metric, utility, weights_by_metric[metric]))
            if capability_weight:
                components.append(
                    (
                        "capabilities",
                        Decimal(len(candidate.evaluation.evidence.matched_preferred_capabilities))
                        / preferred_count,
                        relative_capability_weight,
                    )
                )
            known_weight = sum((weight for _, _, weight in components), Decimal(0))
            numerator = sum((utility * weight for _, utility, weight in components), Decimal(0))
            score = min(Decimal(1), numerator / known_weight) if known_weight else None
            contributions = tuple(
                ScoreContribution(dimension=dimension, utility=float(utility), weight=float(weight))
                for dimension, utility, weight in components
            )
            ranked.append(_Rank(candidate, score, known_weight, contributions))
    return sorted(
        ranked,
        key=lambda row: (
            row.known_weight.copy_negate()
            if request.missing_metrics == MissingMetricPolicy.LAST
            else 0,
            row.score.copy_negate() if row.score is not None else 1,
            _key_order(row.candidate.evaluation.key),
        ),
    )


def _scores(ranked: list[_Rank], missing: MissingMetricPolicy) -> tuple[CandidateScore, ...]:
    scores: list[CandidateScore] = []
    for index, row in enumerate(ranked):
        explanation = "Highest-ranked eligible deployment under the requested preferences."
        if index:
            best = ranked[0]
            if missing == MissingMetricPolicy.LAST and row.known_weight < best.known_weight:
                explanation = "Less weighted evidence is known than for the selected deployment."
            elif row.score != best.score:
                explanation = "Lower weighted score than the selected deployment."
            else:
                explanation = "Tied with the selected deployment; sorted later by deployment key."
        scores.append(
            CandidateScore(
                model=row.candidate.entry.model,
                evaluation=row.candidate.evaluation,
                rank=index + 1,
                score=float(row.score) if row.score is not None else None,
                contributions=row.contributions,
                known_weight=float(row.known_weight),
                explanation=explanation,
            )
        )
    return tuple(scores)


def _select(entries: tuple[_Entry, ...], request: ModelSelectionRequest) -> ModelSelectionResult:
    if len(entries) > request.candidate_limit:
        raise failure(ErrorCode.LIMIT_EXCEEDED, "Selection candidate limit exceeded")
    weights = request.weights or _WEIGHTS[request.strategy]
    now = _evaluation_time(request)
    eligible: list[_Candidate] = []
    rejected: list[ModelEvaluationResult] = []
    for entry in sorted(entries, key=lambda row: _key_order(row.record.profile.key)):
        result = _evaluate(entry, request, now)
        if result.eligible and request.missing_metrics == MissingMetricPolicy.REJECT:
            missing = tuple(
                RejectionReason(code=RejectionCode.UNKNOWN_METRIC, field=metric)
                for metric in Metric
                if metric in result.evidence.unknown_metrics and getattr(weights, metric.value)
            )
            if missing:
                result = result.model_copy(
                    update={
                        "checks": result.checks
                        + tuple(
                            ConstraintCheck(field=item.field, status=CheckStatus.REJECTED)
                            for item in missing
                        ),
                        "rejections": missing,
                        "eligible": False,
                    }
                )
        if result.eligible:
            values = {item.metric: Decimal(str(item.value)) for item in result.evidence.metrics}
            eligible.append(_Candidate(entry, result, values))
        else:
            rejected.append(result)
    scores = _scores(_ranking(eligible, request, weights), request.missing_metrics)
    return ModelSelectionResult(
        selected=scores[0] if scores else None,
        alternatives=scores[1:],
        rejected=tuple(rejected),
        strategy=request.strategy,
        weights=weights,
        missing_metrics=request.missing_metrics,
        custom_policy=request.custom_policy.id if request.custom_policy is not None else None,
        task=request.task,
        requirements=request.requirements,
        constraints=request.constraints,
        filters=request.filters,
        evaluated_at=now,
        explanation=(
            f"Ranked {len(scores)} eligible deployment(s) by {request.strategy.value}; "
            f"missing metrics: {request.missing_metrics.value}; "
            "ties use ID, version, then deployment."
            if scores
            else "No deployment satisfied the requested requirements and policy."
        ),
    )
