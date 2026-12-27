"""Rank eligible candidates by known evidence and deterministic deployment keys."""

from dataclasses import dataclass
from datetime import datetime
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
from .history import FeedbackSummary, HistoricalFeedback, HistoryStatus, OutcomeObservation
from .profile import ModelKey, _key_order
from .registry import _Entry

_WEIGHTS = {
    Strategy.QUALITY_FIRST: SoftPreferences(quality=1),
    Strategy.COST_FIRST: SoftPreferences(cost=1),
    Strategy.LATENCY_FIRST: SoftPreferences(latency=1),
    Strategy.BALANCED: SoftPreferences(quality=1, cost=1, latency=1),
    Strategy.CAPABILITY_FIRST: SoftPreferences(capabilities=1),
}
_LOWER_IS_BETTER = {Metric.COST, Metric.LATENCY}
# Orders deployments that have no strategy evidence; never reported as a score.
_NEUTRAL = Decimal("0.5")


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


@dataclass(frozen=True, slots=True)
class _History:
    summary: FeedbackSummary
    utility: Decimal | None


def _history(
    feedback: HistoricalFeedback,
    keys: list[ModelKey],
    now: datetime,
    request: ModelSelectionRequest,
) -> dict[ModelKey, _History]:
    latest = now + request.constraints.freshness.max_future_skew
    grouped: dict[ModelKey, list[OutcomeObservation]] = {key: [] for key in keys}
    for item in feedback.history.observations:
        if item.key in grouped:
            grouped[item.key].append(item)
    histories: dict[ModelKey, _History] = {}
    with localcontext(Context(prec=50)):
        minimum = Decimal(str(feedback.min_samples))
        for key, rows in grouped.items():
            rows.sort(key=lambda row: (row.observed_at, row.feedback_id))
            used: list[OutcomeObservation] = []
            stale = future = 0
            for row in rows:
                if row.observed_at > latest:
                    future += 1
                elif feedback.max_age is not None and now - row.observed_at > feedback.max_age:
                    stale += 1
                else:
                    used.append(row)
            samples = sum((Decimal(str(row.confidence)) for row in used), Decimal(0))
            utility = (
                sum(
                    (Decimal(str(row.confidence)) * Decimal(str(row.utility)) for row in used),
                    Decimal(0),
                )
                / samples
                if used
                else None
            )
            if not used:
                status = HistoryStatus.EXCLUDED if rows else HistoryStatus.NONE
            elif samples >= minimum:
                status = HistoryStatus.USED
            else:
                status = HistoryStatus.INSUFFICIENT
            histories[key] = _History(
                FeedbackSummary(
                    status=status,
                    observations=len(used),
                    effective_samples=float(samples),
                    utility=float(utility) if utility is not None else None,
                    newest_observed_at=used[-1].observed_at if used else None,
                    excluded_stale=stale,
                    excluded_future=future,
                    feedback_ids=tuple(row.feedback_id for row in used),
                ),
                utility if status == HistoryStatus.USED else None,
            )
    return histories


def _ranking(
    candidates: list[_Candidate],
    request: ModelSelectionRequest,
    weights: SoftPreferences,
    histories: dict[ModelKey, _History],
) -> list[_Rank]:
    limits: dict[Metric, tuple[Decimal, Decimal]] = {}
    metric_weights = {key: Decimal(str(getattr(weights, key.value))) for key in Metric}
    capability_weight = Decimal(str(weights.capabilities))
    feedback_weight = (
        Decimal(str(request.history.weight)) if histories and request.history else Decimal(0)
    )
    scale = max(capability_weight, feedback_weight, *metric_weights.values())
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
        relative_feedback_weight = feedback_weight / scale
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
            history = histories.get(candidate.evaluation.key)
            if history is not None and history.utility is not None:
                components.append(
                    ("historical_feedback", history.utility, relative_feedback_weight)
                )
            total_weight = sum((weight for _, _, weight in components), Decimal(0))
            numerator = sum((utility * weight for _, utility, weight in components), Decimal(0))
            score = min(Decimal(1), numerator / total_weight) if total_weight else None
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
            # History refines strategy evidence but never stands in for it. Deployments without
            # strategy evidence rank after those with it; among them, known outcomes are
            # compared with a neutral midpoint, so unknown performance sits between good and
            # poor recorded performance instead of below both.
            not row.known_weight,
            (row.score if row.score is not None else _NEUTRAL).copy_negate(),
            _key_order(row.candidate.evaluation.key),
        ),
    )


_HISTORY_NOTES = {
    HistoryStatus.USED: " Recorded outcomes for this task contributed to the score.",
    HistoryStatus.INSUFFICIENT: (
        " Recorded outcomes did not contribute: their summed confidence is below min_samples."
    ),
    HistoryStatus.EXCLUDED: (
        " Recorded outcomes did not contribute: all were older than max_age or future-dated."
    ),
    HistoryStatus.NONE: (
        " No outcomes were recorded for this task; missing history is not poor performance."
    ),
}


def _order_value(row: _Rank) -> Decimal:
    return row.score if row.score is not None else _NEUTRAL


def _explanation(row: _Rank, best: _Rank, missing: MissingMetricPolicy) -> str:
    if missing == MissingMetricPolicy.LAST and row.known_weight < best.known_weight:
        return "Less weighted evidence is known than for the selected deployment."
    if not row.known_weight and best.known_weight:
        return "No strategy metric is known; ranked after deployments with known metrics."
    if _order_value(row) == _order_value(best):
        return "Tied with the selected deployment; sorted later by deployment key."
    if row.score is None:
        return (
            "No scoring dimension is known; the selected deployment has better recorded outcomes."
        )
    if best.score is None:
        return "Recorded outcomes fall below the neutral midpoint used for unknown performance."
    return "Lower weighted score than the selected deployment."


def _scores(
    ranked: list[_Rank], missing: MissingMetricPolicy, histories: dict[ModelKey, _History]
) -> tuple[CandidateScore, ...]:
    scores: list[CandidateScore] = []
    for index, row in enumerate(ranked):
        history = histories.get(row.candidate.evaluation.key)
        explanation = (
            _explanation(row, ranked[0], missing)
            if index
            else "Highest-ranked eligible deployment under the requested preferences."
        )
        if history is not None:
            explanation += _HISTORY_NOTES[history.summary.status]
        scores.append(
            CandidateScore(
                model=row.candidate.entry.model,
                evaluation=row.candidate.evaluation,
                rank=index + 1,
                score=float(row.score) if row.score is not None else None,
                contributions=row.contributions,
                known_weight=float(row.known_weight),
                feedback=history.summary if history is not None else None,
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
    histories: dict[ModelKey, _History] = {}
    if request.history is not None:
        histories = _history(
            request.history, [row.evaluation.key for row in eligible], now, request
        )
    ranked = _ranking(eligible, request, weights, histories)
    influenced = bool(histories) and [row.candidate.evaluation.key for row in ranked] != [
        row.candidate.evaluation.key for row in _ranking(eligible, request, weights, {})
    ]
    scores = _scores(ranked, request.missing_metrics, histories)
    explanation = "No deployment satisfied the requested requirements and policy."
    if scores:
        explanation = (
            f"Ranked {len(scores)} eligible deployment(s) by {request.strategy.value}; "
            f"missing metrics: {request.missing_metrics.value}; "
            "ties use ID, version, then deployment."
        )
        if request.history is not None:
            explanation += (
                " Outcome history refines strategy evidence; deployments without usable history"
                " are not penalized."
            )
        if influenced:
            explanation += " Recorded outcomes for this task changed the ranking."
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
        feedback_influenced=influenced,
        explanation=explanation,
    )
