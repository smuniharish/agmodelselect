import random
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from hypothesis import given, settings
from hypothesis.strategies import integers, permutations
from pydantic import ValidationError

from agmodelselect import (
    AGModelSelect,
    Capability,
    EvidenceSource,
    FeedbackHistory,
    FreshnessPolicy,
    HistoricalFeedback,
    HistoryStatus,
    LLMProfile,
    LLMRequirements,
    MissingMetricPolicy,
    ModelKey,
    ModelRegistrationRequest,
    ModelSelectionRequest,
    OutcomeObservation,
    OutcomeReportRequest,
    PerformanceEvidence,
    PerformanceMetric,
    RejectionCode,
    SelectionConstraints,
    SoftPreferences,
    Strategy,
)

NOW = datetime(2026, 1, 1, tzinfo=UTC)
FAST = ModelKey(id="fast")
SLOW = ModelKey(id="slow")
SLOW_2 = ModelKey(id="slow", version="2")


def _outcome(key, number, *, success=True, task="chat", quality=None, confidence=1, age=1):
    return OutcomeObservation(
        key=key,
        task=task,
        outcome="success" if success else "failure",
        quality=quality,
        confidence=confidence,
        observed_at=NOW - timedelta(minutes=age),
        feedback_id=UUID(int=number),
    )


def _history(*observations, task="chat", **options):
    return HistoricalFeedback(
        history=FeedbackHistory(task=task, retrieved_at=NOW, observations=observations),
        **options,
    )


def _register(runtime, **profiles):
    models = {}
    for name, (latency, extra) in profiles.items():
        models[name] = object()
        profile = LLMProfile(
            model_id=name,
            name=name,
            performance=(
                PerformanceEvidence(
                    metric=PerformanceMetric.P95_LATENCY_MS,
                    source=EvidenceSource.MEASURED,
                    observed_at=NOW,
                    reference="bench",
                    value=latency,
                ),
            ),
            **extra,
        )
        runtime.register(ModelRegistrationRequest(profile=profile, model=models[name]))
    return models


def _select(runtime, history=None, task="chat", **options):
    return runtime.select(
        ModelSelectionRequest(
            task=task,
            evaluated_at=NOW,
            strategy=Strategy.WEIGHTED,
            weights=SoftPreferences(latency=1),
            history=history,
            **options,
        )
    )


def _poor_fast_good_slow():
    return (
        *(_outcome(FAST, number, success=False) for number in range(3)),
        *(_outcome(SLOW, number, quality=0.9) for number in range(3, 6)),
    )


def test_cold_start_ranks_without_history(runtime):
    models = _register(runtime, fast=(10, {}), slow=(20, {}))
    result = _select(runtime)
    assert result.selected.model is models["fast"]
    assert result.selected.feedback is None
    assert not result.feedback_influenced
    empty = _select(runtime, _history())
    assert empty.selected.model is models["fast"]
    assert empty.selected.feedback.status == HistoryStatus.NONE
    assert empty.selected.feedback.utility is None
    assert not empty.feedback_influenced
    assert [row.dimension for row in empty.selected.contributions] == ["latency"]


def test_reliable_history_reorders_eligible_candidates(runtime):
    models = _register(runtime, fast=(10, {}), slow=(20, {}))
    result = _select(runtime, _history(*_poor_fast_good_slow(), weight=2))
    selected, alternative = result.selected, result.alternatives[0]
    assert selected.model is models["slow"]
    assert alternative.model is models["fast"]
    assert result.feedback_influenced
    assert result.explanation.endswith("Recorded outcomes for this task changed the ranking.")
    assert selected.explanation.endswith(
        "Recorded outcomes for this task contributed to the score."
    )
    assert selected.known_weight == alternative.known_weight == 0.5
    assert [row.dimension for row in selected.contributions] == ["latency", "historical_feedback"]
    summary = selected.feedback
    assert (summary.status, summary.observations, summary.effective_samples) == (
        HistoryStatus.USED,
        3,
        3,
    )
    assert summary.utility == pytest.approx(0.9)
    assert summary.feedback_ids == tuple(UUID(int=number) for number in range(3, 6))
    assert summary.newest_observed_at == NOW - timedelta(minutes=1)
    assert alternative.feedback.utility == 0


def test_history_that_does_not_change_order_is_not_reported_as_influential(runtime):
    _register(runtime, fast=(10, {}), slow=(20, {}))
    history = _history(*(_outcome(FAST, number) for number in range(3)))
    result = _select(runtime, history)
    assert result.selected.evaluation.key == FAST
    assert result.selected.feedback.status == HistoryStatus.USED
    assert not result.feedback_influenced
    assert "changed the ranking" not in result.explanation


def test_low_confidence_or_sparse_history_is_reported_but_not_scored(runtime):
    _register(runtime, fast=(10, {}), slow=(20, {}))
    sparse = _history(
        _outcome(FAST, 1, success=False),
        _outcome(SLOW, 2, confidence=0.5),
        _outcome(SLOW, 3, confidence=0.5),
        _outcome(SLOW, 4, confidence=0.5),
        min_samples=2,
        weight=10,
    )
    result = _select(runtime, sparse)
    assert result.selected.evaluation.key == FAST
    assert not result.feedback_influenced
    for candidate in (result.selected, *result.alternatives):
        assert candidate.feedback.status == HistoryStatus.INSUFFICIENT
        assert [row.dimension for row in candidate.contributions] == ["latency"]
    assert result.alternatives[0].feedback.effective_samples == 1.5


def test_history_for_another_task_or_version_never_applies(runtime):
    _register(runtime, fast=(10, {}), slow=(20, {"version": "2"}))
    code = _history(
        *(_outcome(FAST, number, success=False, task="code") for number in range(3)),
        *(_outcome(SLOW_2, number, task="code") for number in range(3, 6)),
        task="code",
        weight=5,
    )
    assert _select(runtime, code, task="code").selected.evaluation.key.id == "slow"
    with pytest.raises(ValidationError, match="task"):
        _select(runtime, code)
    previous_version = _history(
        *(_outcome(SLOW, number, quality=1) for number in range(3)),
        *(_outcome(FAST, number, success=False) for number in range(3, 6)),
        weight=5,
    )
    result = _select(runtime, previous_version)
    upgraded = result.alternatives[0]
    assert upgraded.evaluation.key == SLOW_2
    assert upgraded.feedback.status == HistoryStatus.NONE
    assert [row.dimension for row in upgraded.contributions] == ["latency"]


def test_history_task_must_match_the_request_task():
    with pytest.raises(ValidationError, match="task"):
        ModelSelectionRequest(task="code", history=_history())


def test_stale_and_future_outcomes_are_excluded(runtime):
    _register(runtime, fast=(10, {}), slow=(20, {}))
    history = _history(
        *(_outcome(FAST, number, success=False, age=120) for number in range(3)),
        *(_outcome(SLOW, number, quality=1, age=-5) for number in range(3, 6)),
        max_age=timedelta(hours=1),
        weight=5,
    )
    result = _select(runtime, history)
    assert result.selected.evaluation.key == FAST
    assert not result.feedback_influenced
    fast, slow = result.selected.feedback, result.alternatives[0].feedback
    excluded = HistoryStatus.EXCLUDED
    assert (fast.status, fast.excluded_stale, fast.excluded_future) == (excluded, 3, 0)
    assert (slow.status, slow.excluded_stale, slow.excluded_future) == (excluded, 0, 3)
    skewed = _select(
        runtime,
        history,
        constraints=SelectionConstraints(
            freshness=FreshnessPolicy(max_future_skew=timedelta(minutes=10))
        ),
    )
    slow = skewed.alternatives[0].feedback
    assert (slow.status, slow.excluded_future) == (HistoryStatus.USED, 0)


def test_conflicting_outcomes_are_averaged_by_confidence(runtime):
    _register(runtime, fast=(10, {}), slow=(20, {}))
    history = _history(
        _outcome(FAST, 1, quality=1, confidence=0.5),
        _outcome(FAST, 2, success=False, confidence=1),
        _outcome(FAST, 3, quality=0.4, confidence=1),
        _outcome(FAST, 4, confidence=0.5),
        min_samples=1,
    )
    summary = _select(runtime, history).selected.feedback
    assert summary.effective_samples == 3
    assert summary.utility == pytest.approx((0.5 + 0 + 0.4 + 0.5) / 3)


def test_ranking_is_deterministic_for_any_observation_order(runtime):
    _register(runtime, fast=(10, {}), slow=(20, {}))
    observations = list(_poor_fast_good_slow())
    expected = _select(runtime, _history(*observations, weight=2)).model_dump()
    generator = random.Random(7)  # noqa: S311 -- reproducible shuffles
    for _ in range(5):
        generator.shuffle(observations)
        assert _select(runtime, _history(*observations, weight=2)).model_dump() == expected


def test_history_cannot_override_hard_constraints(runtime):
    models = _register(
        runtime,
        fast=(10, {"capabilities": (Capability(id="coding"),)}),
        slow=(20, {"availability": "unavailable", "capabilities": (Capability(id="coding"),)}),
        plain=(30, {}),
    )
    glowing = _history(
        *(_outcome(SLOW, number, quality=1) for number in range(5)),
        *(_outcome(ModelKey(id="plain"), number, quality=1) for number in range(5, 10)),
        *(_outcome(FAST, number, success=False) for number in range(10, 15)),
        weight=100,
    )
    result = _select(
        runtime,
        glowing,
        requirements=LLMRequirements(capabilities=frozenset({"coding"})),
    )
    assert result.selected.model is models["fast"]
    assert not result.alternatives
    assert {row.key.id: row.rejections[0].code for row in result.rejected} == {
        "plain": RejectionCode.CAPABILITY,
        "slow": RejectionCode.UNAVAILABLE,
    }


POOR = ModelKey(id="poor")
GOOD = ModelKey(id="good")
UNKNOWN = ModelKey(id="unknown")
SPARSE = ModelKey(id="sparse")


def _register_unmeasured(runtime, *keys):
    """Register deployments without latency evidence, so outcomes are their only evidence."""
    for key in keys:
        runtime.register(
            ModelRegistrationRequest(profile=LLMProfile(model_id=key.id, name=key.id), model=key)
        )


def _ranked(result):
    return [row.evaluation.key for row in (result.selected, *result.alternatives)]


def _graded_history(**options):
    return _history(
        *(_outcome(POOR, number, success=False) for number in range(3)),
        *(_outcome(GOOD, number, quality=0.9) for number in range(3, 6)),
        _outcome(SPARSE, 6, success=False),
        **options,
    )


@pytest.mark.parametrize("policy", [MissingMetricPolicy.LAST, MissingMetricPolicy.IGNORE])
def test_missing_history_never_ranks_below_known_poor_history(runtime, policy):
    _register_unmeasured(runtime, POOR, GOOD, UNKNOWN, SPARSE)
    result = _select(runtime, _graded_history(), missing_metrics=policy)
    # Unknown and insufficient history sit at the neutral midpoint, between good and poor.
    assert _ranked(result) == [GOOD, SPARSE, UNKNOWN, POOR]
    by_key = {row.evaluation.key: row for row in (result.selected, *result.alternatives)}
    assert by_key[GOOD].score == pytest.approx(0.9)
    assert by_key[POOR].score == 0
    # The midpoint orders, but is never reported as a score.
    assert by_key[UNKNOWN].score is None
    assert by_key[SPARSE].score is None
    assert by_key[UNKNOWN].feedback.status == HistoryStatus.NONE
    assert by_key[SPARSE].feedback.status == HistoryStatus.INSUFFICIENT
    assert by_key[UNKNOWN].explanation.endswith("missing history is not poor performance.")
    assert "Tied with the selected" not in by_key[UNKNOWN].explanation
    assert by_key[UNKNOWN].explanation.startswith("No scoring dimension is known")
    assert by_key[SPARSE].explanation.endswith("summed confidence is below min_samples.")
    assert by_key[POOR].explanation.startswith("Lower weighted score")
    assert "deployments without usable history are not penalized" in result.explanation
    assert result.feedback_influenced


def test_unknown_history_outranks_known_poor_history_alone(runtime):
    _register_unmeasured(runtime, POOR, UNKNOWN)
    result = _select(runtime, _history(*(_outcome(POOR, n, success=False) for n in range(3))))
    assert _ranked(result) == [UNKNOWN, POOR]
    assert result.selected.score is None
    assert result.alternatives[0].explanation.startswith(
        "Recorded outcomes fall below the neutral midpoint"
    )


def test_all_unknown_or_all_known_history_orders_deterministically(runtime):
    _register_unmeasured(runtime, UNKNOWN, POOR, GOOD)
    unknown = _select(runtime, _history())
    assert _ranked(unknown) == [GOOD, POOR, UNKNOWN]
    assert {row.score for row in (unknown.selected, *unknown.alternatives)} == {None}
    assert unknown.alternatives[0].explanation.startswith("Tied with the selected deployment")
    assert not unknown.feedback_influenced
    known = _select(
        runtime,
        _history(
            *(_outcome(POOR, n, success=False) for n in range(3)),
            *(_outcome(GOOD, n, quality=0.6) for n in range(3, 6)),
            *(_outcome(UNKNOWN, n, quality=0.6) for n in range(6, 9)),
        ),
    )
    # Equal recorded utility ties, then sorts by deployment key.
    assert _ranked(known) == [GOOD, UNKNOWN, POOR]
    assert known.alternatives[0].explanation.startswith("Tied with the selected deployment")


@pytest.mark.parametrize("policy", [MissingMetricPolicy.LAST, MissingMetricPolicy.IGNORE])
def test_strategy_evidence_ranks_ahead_of_outcomes_alone(runtime, policy):
    _register(runtime, fast=(10, {}), slow=(20, {}))
    _register_unmeasured(runtime, POOR, GOOD, UNKNOWN)
    history = _history(
        *(_outcome(FAST, n, quality=0.2) for n in range(3)),
        *(_outcome(GOOD, n) for n in range(3, 6)),
        *(_outcome(POOR, n, success=False) for n in range(6, 9)),
        weight=0.5,
    )
    result = _select(runtime, history, missing_metrics=policy)
    assert _ranked(result) == [FAST, SLOW, GOOD, UNKNOWN, POOR]
    first_unmeasured = result.alternatives[1].explanation
    expected = (
        "Less weighted evidence is known"
        if policy == MissingMetricPolicy.LAST
        else "No strategy metric is known; ranked after deployments with known metrics."
    )
    assert first_unmeasured.startswith(expected)
    assert result.alternatives[0].explanation.startswith("Lower weighted score")


def test_outcomes_alone_cannot_satisfy_a_reject_missing_metrics_policy(runtime):
    _register_unmeasured(runtime, POOR, GOOD)
    result = _select(runtime, _graded_history(), missing_metrics=MissingMetricPolicy.REJECT)
    assert result.selected is None
    assert {row.key for row in result.rejected} == {POOR, GOOD}
    assert all(row.rejections[0].code == RejectionCode.UNKNOWN_METRIC for row in result.rejected)


def test_excluded_history_is_reported_distinctly_from_no_history(runtime):
    _register_unmeasured(runtime, POOR, UNKNOWN)
    stale = _history(
        *(_outcome(POOR, n, success=False, age=120) for n in range(3)),
        max_age=timedelta(hours=1),
    )
    result = _select(runtime, stale)
    assert _ranked(result) == [POOR, UNKNOWN]
    poor, unknown = result.selected, result.alternatives[0]
    assert (poor.feedback.status, poor.score) == (HistoryStatus.EXCLUDED, None)
    assert poor.explanation.endswith("all were older than max_age or future-dated.")
    assert unknown.feedback.status == HistoryStatus.NONE
    assert not result.feedback_influenced


@settings(max_examples=30, deadline=None)
@given(order=permutations([POOR, GOOD, UNKNOWN, SPARSE, FAST]), seed=integers(0, 1_000))
def test_ranking_with_unknown_history_ignores_registration_and_observation_order(order, seed):
    runtime = AGModelSelect()
    for key in order:
        if key == FAST:
            _register(runtime, fast=(10, {}))
        else:
            _register_unmeasured(runtime, key)
    observations = [
        *_graded_history().history.observations,
        *(_outcome(FAST, n, quality=0.1) for n in range(7, 10)),
    ]
    random.Random(seed).shuffle(observations)  # noqa: S311 -- reproducible shuffles
    result = _select(runtime, _history(*observations))
    assert _ranked(result) == [FAST, GOOD, SPARSE, UNKNOWN, POOR]
    assert [row.rank for row in (result.selected, *result.alternatives)] == [1, 2, 3, 4, 5]


def test_outcome_contracts_validate_consistency():
    with pytest.raises(ValidationError, match="quality"):
        OutcomeReportRequest(key=FAST, outcome="failure", quality=0.5, observed_at=NOW)
    with pytest.raises(ValidationError, match="currency"):
        OutcomeReportRequest(key=FAST, outcome="success", cost=1, observed_at=NOW)
    with pytest.raises(ValidationError):
        OutcomeReportRequest(key=FAST, outcome="success", confidence=0, observed_at=NOW)
    assert _outcome(FAST, 1).utility == 1
    assert _outcome(FAST, 1, quality=0.25).utility == 0.25
    assert _outcome(FAST, 1, success=False).utility == 0


def test_history_snapshot_rejects_other_tasks_and_duplicates():
    with pytest.raises(ValidationError, match="task"):
        _history(_outcome(FAST, 1, task="code"))
    with pytest.raises(ValidationError, match="once"):
        _history(_outcome(FAST, 1), _outcome(SLOW, 1))
