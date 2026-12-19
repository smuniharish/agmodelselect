import random
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from pydantic import ValidationError

from agmodelselect import (
    Capability,
    EvidenceSource,
    FeedbackHistory,
    FreshnessPolicy,
    HistoricalFeedback,
    HistoryStatus,
    LLMProfile,
    LLMRequirements,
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
    assert (fast.status, fast.excluded_stale, fast.excluded_future) == (HistoryStatus.NONE, 3, 0)
    assert (slow.status, slow.excluded_stale, slow.excluded_future) == (HistoryStatus.NONE, 0, 3)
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
