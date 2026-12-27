import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from feedback_manager import (
    CloseFeedbackRequest,
    FeedbackCategory,
    FeedbackIdRequest,
    FeedbackManager,
    FeedbackManagerConfig,
    FeedbackSource,
    FeedbackTarget,
    FeedbackTargetType,
    SubmitFeedbackRequest,
)
from feedback_manager.contracts import FeedbackRedactionPolicy
from feedback_manager.storage import InMemoryFeedbackStore
from hypothesis import given, settings
from hypothesis.strategies import integers, lists, sampled_from

from agmodelselect import (
    AGModelSelect,
    AGModelSelectError,
    ErrorCode,
    FeedbackHistoryRequest,
    HistoricalFeedback,
    HistoryStatus,
    LLMProfile,
    ModelKey,
    ModelRegistrationRequest,
    ModelSelectionRequest,
    OutcomeReportRequest,
    OutcomeRetractionRequest,
    RegistrySettings,
    SelectionRecordRequest,
)

NOW = datetime.now(UTC)
CHAT = ModelKey(id="chat")
STEADY = ModelKey(id="steady")


def _run(coroutine):
    return asyncio.run(coroutine)


def _runtime(manager=None):
    runtime = AGModelSelect(RegistrySettings(feedback_manager=manager))
    for key in (CHAT, STEADY):
        runtime.register(
            ModelRegistrationRequest(profile=LLMProfile(model_id=key.id, name=key.id), model=key)
        )
    return runtime


def _report(key=CHAT, **fields):
    values = {"key": key, "task": "chat", "outcome": "success", "observed_at": NOW} | fields
    return OutcomeReportRequest.model_validate(values)


async def _stored(manager, feedback_id):
    event = await manager.get(FeedbackIdRequest(feedback_id=feedback_id))
    assert event is not None
    return event


def _foreign(
    manager,
    *,
    target_id,
    feedback_type="agmodelselect.outcome",
    payload=None,
    category="model_selection",
    source=FeedbackSource.SYSTEM,
    **extra,
):
    return manager.submit(
        SubmitFeedbackRequest(
            source=source,
            category=FeedbackCategory(category),
            feedback_type=feedback_type,
            target=FeedbackTarget(
                type=FeedbackTargetType("agmodelselect.deployment"), id=target_id
            ),
            payload=payload or {},
            **extra,
        )
    )


def test_selection_outcomes_round_trip_and_rank_future_selections():
    manager = FeedbackManager()
    runtime = _runtime(manager)

    async def scenario():
        result = runtime.select(ModelSelectionRequest(task="chat", evaluated_at=NOW))
        assert result.selected is not None
        assert result.selected.model is CHAT
        record = await runtime.record_selection(
            SelectionRecordRequest(result=result, idempotency_key="selection-1")
        )
        replay = await runtime.record_selection(
            SelectionRecordRequest(result=result, idempotency_key="selection-1")
        )
        assert record == replay
        assert record.selected == CHAT
        stored = await _stored(manager, record.feedback_id)
        assert stored.observed_at == NOW
        assert stored.payload["ranked"][0]["id"] == "chat"
        assert stored.payload["feedback_influenced"] is False
        for number in range(3):
            observed = NOW - timedelta(minutes=number)
            failure = await runtime.report_outcome(
                _report(
                    outcome="failure",
                    observed_at=observed,
                    selection_id=record.selection_id,
                    latency_ms=900,
                    cost=0.02,
                    currency="USD",
                )
            )
            assert failure.selection_id == record.selection_id
            event = await _stored(manager, failure.feedback_id)
            assert event.category == FeedbackCategory.FAILURE
            assert event.observed_at == observed
            assert "observed_at" not in event.payload
            assert event.payload["latency_ms"] == 900
            success = await runtime.report_outcome(
                _report(STEADY, quality=0.8, observed_at=observed, source="evaluator")
            )
            event = await _stored(manager, success.feedback_id)
            assert (event.category, event.source) == (FeedbackCategory.COMPLETION, "evaluator")
        await runtime.report_outcome(_report(STEADY, task="code"))
        return await runtime.load_history(FeedbackHistoryRequest(task="chat"))

    history = _run(scenario())
    assert len(history.observations) == 6
    assert [item.key for item in history.observations] == [CHAT] * 3 + [STEADY] * 3
    assert history.observations[0].observed_at < history.observations[2].observed_at
    assert history.invalid_records == 0
    result = runtime.select(
        ModelSelectionRequest(
            task="chat", evaluated_at=NOW, history=HistoricalFeedback(history=history)
        )
    )
    assert result.selected is not None
    assert result.selected.model is STEADY
    assert result.feedback_influenced
    assert result.selected.feedback is not None
    assert result.selected.feedback.status == HistoryStatus.USED


def test_cold_start_and_empty_selection_records():
    runtime = AGModelSelect()

    async def scenario():
        history = await runtime.load_history(FeedbackHistoryRequest(task="chat"))
        assert history.observations == ()
        empty = runtime.select(ModelSelectionRequest(task="chat"))
        record = await runtime.record_selection(SelectionRecordRequest(result=empty))
        assert record.selected is None
        return history

    history = _run(scenario())
    selected = (
        _runtime()
        .select(ModelSelectionRequest(task="chat", history=HistoricalFeedback(history=history)))
        .selected
    )
    assert selected is not None
    assert selected.feedback is not None
    assert selected.feedback.status == HistoryStatus.NONE


def test_history_can_be_limited_to_keys_recent_records_and_an_observation_window():
    runtime = _runtime()

    async def scenario():
        for number in range(3):
            await runtime.report_outcome(_report(observed_at=NOW - timedelta(minutes=number)))
            await runtime.report_outcome(_report(STEADY))
        # Reported last but observed long ago, so the window excludes it before the limit applies.
        await runtime.report_outcome(_report(observed_at=NOW - timedelta(days=1)))
        return await runtime.load_history(
            FeedbackHistoryRequest(
                task="chat",
                keys=frozenset({CHAT}),
                limit_per_deployment=2,
                observed_after=NOW - timedelta(hours=1),
            )
        )

    history = _run(scenario())
    assert [item.key for item in history.observations] == [CHAT, CHAT]
    # The limit keeps the most recently reported records, returned oldest observation first.
    assert [item.observed_at for item in history.observations] == [
        NOW - timedelta(minutes=2),
        NOW - timedelta(minutes=1),
    ]


def test_outcome_replays_must_repeat_the_original_report():
    manager = FeedbackManager()
    runtime = _runtime(manager)

    async def scenario():
        first = await runtime.report_outcome(_report(idempotency_key="outcome-1"))
        # A retry may carry a newly generated observation time.
        retry = _report(idempotency_key="outcome-1", observed_at=NOW + timedelta(seconds=5))
        assert await runtime.report_outcome(retry) == first
        for changed in (
            {"key": STEADY},
            {"key": ModelKey(id="chat", version="2")},
            {"key": ModelKey(id="chat", deployment="eu")},
            {"task": "code"},
            {"outcome": "failure"},
            {"source": "evaluator"},
        ):
            with pytest.raises(AGModelSelectError) as conflict:
                await runtime.report_outcome(_report(idempotency_key="outcome-1", **changed))
            assert conflict.value.info.code == ErrorCode.CONFLICT
        result = runtime.select(ModelSelectionRequest(task="chat"))
        with pytest.raises(AGModelSelectError) as conflict:
            await runtime.record_selection(
                SelectionRecordRequest(result=result, idempotency_key="outcome-1")
            )
        assert conflict.value.info.code == ErrorCode.CONFLICT
        await runtime.record_selection(SelectionRecordRequest(result=result, idempotency_key="s"))
        with pytest.raises(AGModelSelectError) as conflict:
            await runtime.report_outcome(_report(idempotency_key="s"))
        assert conflict.value.info.code == ErrorCode.CONFLICT
        await _foreign(
            manager,
            target_id="chat///chat",
            category="completion",
            source=FeedbackSource("application"),
            idempotency_key="broken",
        )
        with pytest.raises(AGModelSelectError) as rejected:
            await runtime.report_outcome(_report(idempotency_key="broken"))
        assert rejected.value.info.code == ErrorCode.FEEDBACK_REJECTED
        history = await runtime.load_history(FeedbackHistoryRequest(task="chat"))
        assert [item.feedback_id for item in history.observations] == [first.feedback_id]

    _run(scenario())


def test_concurrent_duplicate_reports_store_one_outcome():
    runtime = _runtime()

    async def scenario():
        reports = await asyncio.gather(
            *(runtime.report_outcome(_report(idempotency_key="same")) for _ in range(8))
        )
        assert len({item.feedback_id for item in reports}) == 1
        return await runtime.load_history(FeedbackHistoryRequest(task="chat"))

    assert len(_run(scenario()).observations) == 1


def test_selection_replays_must_repeat_the_original_decision():
    runtime = _runtime()

    async def scenario():
        result = runtime.select(ModelSelectionRequest(task="chat", evaluated_at=NOW))
        record = await runtime.record_selection(
            SelectionRecordRequest(result=result, idempotency_key="decision")
        )
        explicit = SelectionRecordRequest(
            result=result, selection_id=record.selection_id, idempotency_key="decision"
        )
        assert await runtime.record_selection(explicit) == record
        other_id = SelectionRecordRequest(
            result=result, selection_id=uuid4(), idempotency_key="decision"
        )
        other_decision = SelectionRecordRequest(
            result=runtime.select(ModelSelectionRequest(task="code", evaluated_at=NOW)),
            idempotency_key="decision",
        )
        for request in (other_id, other_decision):
            with pytest.raises(AGModelSelectError) as conflict:
                await runtime.record_selection(request)
            assert conflict.value.info.code == ErrorCode.CONFLICT

    _run(scenario())


class _SelectionRedaction(FeedbackRedactionPolicy):
    def __init__(self, change):
        self.change = change

    def redact(self, feedback):
        if feedback.feedback_type != "agmodelselect.selection":
            return feedback
        return feedback.model_copy(update={"payload": self.change(dict(feedback.payload))})


def _without(name):
    return lambda payload: {key: value for key, value in payload.items() if key != name}


def _swap_selected(payload):
    steady = {"id": "steady", "version": None, "deployment": None}
    return payload | {"selected": steady, "ranked": [steady, *payload["ranked"][1:]]}


@pytest.mark.parametrize(
    "change",
    [
        _without("selected"),
        _without("strategy"),
        _without("ranked"),
        _without("feedback_influenced"),
        lambda payload: payload | {"selected": {"id": "steady"}},
        lambda payload: payload | {"rejected": "everything"},
        _swap_selected,
        lambda payload: {"selected": 5},
    ],
    ids=[
        "no-selected",
        "no-strategy",
        "no-ranked",
        "no-feedback-flag",
        "selected-not-ranked-first",
        "malformed-rejected",
        "different-decision",
        "malformed",
    ],
)
def test_selection_records_altered_in_storage_are_rejected(change):
    runtime = _runtime(
        FeedbackManager(FeedbackManagerConfig(redaction_policy=_SelectionRedaction(change)))
    )

    async def scenario():
        result = runtime.select(ModelSelectionRequest(task="chat"))
        with pytest.raises(AGModelSelectError) as rejected:
            await runtime.record_selection(SelectionRecordRequest(result=result))
        assert rejected.value.info.code == ErrorCode.FEEDBACK_REJECTED
        assert "steady" not in rejected.value.info.message

    _run(scenario())


def test_redaction_that_keeps_the_decision_is_accepted():
    marked = _SelectionRedaction(lambda payload: payload | {"redacted": True})
    runtime = _runtime(FeedbackManager(FeedbackManagerConfig(redaction_policy=marked)))
    result = runtime.select(ModelSelectionRequest(task="chat"))
    record = _run(runtime.record_selection(SelectionRecordRequest(result=result)))
    assert record.selected == CHAT


def test_selection_replay_of_a_record_with_a_malformed_target_is_rejected():
    manager = FeedbackManager()
    runtime = _runtime(manager)

    async def scenario():
        await manager.submit(
            SubmitFeedbackRequest(
                source=FeedbackSource.SYSTEM,
                category=FeedbackCategory("model_selection"),
                feedback_type="agmodelselect.selection",
                target=FeedbackTarget(
                    type=FeedbackTargetType("agmodelselect.selection"), id="not-a-uuid"
                ),
                payload={},
                idempotency_key="planted",
            )
        )
        result = runtime.select(ModelSelectionRequest(task="chat"))
        with pytest.raises(AGModelSelectError) as rejected:
            await runtime.record_selection(
                SelectionRecordRequest(result=result, idempotency_key="planted")
            )
        assert rejected.value.info.code == ErrorCode.FEEDBACK_REJECTED

    _run(scenario())


def test_outcomes_whose_category_contradicts_the_payload_are_not_evidence():
    manager = FeedbackManager()
    runtime = _runtime(manager)

    def payload(key, outcome):
        return _report(key, outcome=outcome).model_dump(
            mode="json", exclude={"idempotency_key", "observed_at"}
        )

    async def scenario():
        successes = [await runtime.report_outcome(_report(STEADY)) for _ in range(3)]
        failures = [await runtime.report_outcome(_report(outcome="failure")) for _ in range(3)]
        # Planted records that would make CHAT look perfect and STEADY look broken.
        for _ in range(5):
            await _foreign(
                manager,
                target_id="chat///chat",
                category="failure",
                payload=payload(CHAT, "success"),
            )
            await _foreign(
                manager,
                target_id="steady///chat",
                category="completion",
                payload=payload(STEADY, "failure"),
            )
        valid = {item.feedback_id for item in (*successes, *failures)}
        return valid, await runtime.load_history(FeedbackHistoryRequest(task="chat"))

    valid, history = _run(scenario())
    assert {item.feedback_id for item in history.observations} == valid
    assert history.invalid_records == 10
    result = runtime.select(
        ModelSelectionRequest(task="chat", history=HistoricalFeedback(history=history))
    )
    assert result.selected is not None
    assert result.selected.model is STEADY


def test_retracted_expired_and_unreadable_records_are_not_evidence():
    manager = FeedbackManager()
    runtime = _runtime(manager)

    async def scenario():
        kept = await runtime.report_outcome(_report())
        retracted = await runtime.report_outcome(_report(outcome="failure"))
        expired = await runtime.report_outcome(_report(outcome="failure"))
        receipt = await runtime.retract_outcome(
            OutcomeRetractionRequest(feedback_id=retracted.feedback_id, reason="reported_twice")
        )
        assert receipt.feedback_id == retracted.feedback_id
        await manager.expire(FeedbackIdRequest(feedback_id=expired.feedback_id))
        await _foreign(manager, target_id="chat///chat", feedback_type="other")
        await _foreign(manager, target_id="chat///chat", payload={"key": "nonsense"})
        mismatch = _report(STEADY).model_dump(
            mode="json", exclude={"idempotency_key", "observed_at"}
        )
        await _foreign(manager, target_id="chat///chat", payload=mismatch, observed_at=NOW)
        return kept, await runtime.load_history(FeedbackHistoryRequest(task="chat"))

    kept, history = _run(scenario())
    assert [item.feedback_id for item in history.observations] == [kept.feedback_id]
    # The query skips other feedback types; malformed and mismatched outcomes are counted.
    assert history.invalid_records == 2


def test_retraction_errors_are_explicit():
    manager = FeedbackManager()
    runtime = _runtime(manager)

    async def scenario():
        with pytest.raises(AGModelSelectError) as missing:
            await runtime.retract_outcome(OutcomeRetractionRequest(feedback_id=uuid4()))
        assert missing.value.info.code == ErrorCode.NOT_FOUND
        selection = await runtime.record_selection(
            SelectionRecordRequest(result=runtime.select(ModelSelectionRequest()))
        )
        with pytest.raises(AGModelSelectError) as wrong_type:
            await runtime.retract_outcome(
                OutcomeRetractionRequest(feedback_id=selection.feedback_id)
            )
        assert wrong_type.value.info.code == ErrorCode.NOT_FOUND
        resolved = await runtime.report_outcome(_report())
        identifier = FeedbackIdRequest(feedback_id=resolved.feedback_id)
        await manager.acknowledge(identifier)
        await manager.mark_handled(identifier)
        await manager.resolve(CloseFeedbackRequest(feedback_id=resolved.feedback_id))
        with pytest.raises(AGModelSelectError) as closed:
            await runtime.retract_outcome(
                OutcomeRetractionRequest(feedback_id=resolved.feedback_id)
            )
        assert closed.value.info.code == ErrorCode.CONFLICT
        history = await runtime.load_history(FeedbackHistoryRequest(task="chat"))
        assert [item.feedback_id for item in history.observations] == [resolved.feedback_id]

    _run(scenario())


class _FailingStore(InMemoryFeedbackStore):
    def __init__(self):
        super().__init__()
        self.failing = False
        self.lose_after_get = False
        self.queries_before_failure = None

    async def create(self, feedback):
        if self.failing:
            raise OSError("disk full")
        return await super().create(feedback)

    async def query(self, query):
        if self.queries_before_failure is not None:
            if self.queries_before_failure == 0:
                raise OSError("connection lost")
            self.queries_before_failure -= 1
        if self.failing:
            raise OSError("connection lost")
        return await super().query(query)

    async def get(self, request):
        if self.lose_after_get:
            self.lose_after_get = False
            event = await super().get(request)
            self.failing = True
            return event
        if self.failing:
            return None
        return await super().get(request)


def test_store_failures_surface_as_feedback_unavailable():
    store = _FailingStore()
    runtime = _runtime(FeedbackManager(FeedbackManagerConfig(store=store)))

    async def scenario():
        outcome = await runtime.report_outcome(_report())
        store.failing = True
        with pytest.raises(AGModelSelectError) as error:
            await runtime.report_outcome(_report())
        assert error.value.info.code == ErrorCode.FEEDBACK_UNAVAILABLE
        with pytest.raises(AGModelSelectError) as error:
            await runtime.load_history(FeedbackHistoryRequest(task="chat"))
        assert error.value.info.code == ErrorCode.FEEDBACK_UNAVAILABLE
        store.failing = False
        store.lose_after_get = True
        with pytest.raises(AGModelSelectError) as vanished:
            await runtime.retract_outcome(OutcomeRetractionRequest(feedback_id=outcome.feedback_id))
        assert vanished.value.info.code == ErrorCode.NOT_FOUND
        store.failing = False
        await runtime.report_outcome(_report(STEADY))
        # The store fails after the first deployment was read: no partial history is returned.
        store.queries_before_failure = 1
        with pytest.raises(AGModelSelectError) as error:
            await runtime.load_history(FeedbackHistoryRequest(task="chat"))
        assert error.value.info.code == ErrorCode.FEEDBACK_UNAVAILABLE

    _run(scenario())


class _RefusingRedaction(FeedbackRedactionPolicy):
    def redact(self, feedback):
        raise ValueError("secret detected")


def test_rejected_submissions_are_reported():
    runtime = _runtime(
        FeedbackManager(FeedbackManagerConfig(redaction_policy=_RefusingRedaction()))
    )

    async def scenario():
        with pytest.raises(AGModelSelectError) as error:
            await runtime.report_outcome(_report())
        assert error.value.info.code == ErrorCode.FEEDBACK_REJECTED

    _run(scenario())


def test_inadmissible_newer_records_never_displace_older_valid_outcomes():
    manager = FeedbackManager()
    runtime = _runtime(manager)

    async def scenario():
        success = await runtime.report_outcome(_report(quality=0.9))
        failure = await runtime.report_outcome(_report(outcome="failure"))
        for _ in range(3):
            retracted = await runtime.report_outcome(_report(outcome="failure"))
            await runtime.retract_outcome(
                OutcomeRetractionRequest(feedback_id=retracted.feedback_id)
            )
            expired = await runtime.report_outcome(_report(outcome="failure"))
            await manager.expire(FeedbackIdRequest(feedback_id=expired.feedback_id))
            cancelled = await runtime.report_outcome(_report(outcome="failure"))
            await manager.cancel(CloseFeedbackRequest(feedback_id=cancelled.feedback_id))
        limited = await runtime.load_history(
            FeedbackHistoryRequest(task="chat", limit_per_deployment=2)
        )
        larger = await runtime.load_history(
            FeedbackHistoryRequest(task="chat", limit_per_deployment=50)
        )
        return {success.feedback_id, failure.feedback_id}, limited, larger

    valid, limited, larger = _run(scenario())
    assert {item.feedback_id for item in limited.observations} == valid
    assert {item.feedback_id for item in larger.observations} == valid


def test_every_admissible_lifecycle_state_is_evidence_up_to_the_limit():
    manager = FeedbackManager()
    runtime = _runtime(manager)

    async def scenario():
        reported = [await runtime.report_outcome(_report()) for _ in range(5)]
        ids = [FeedbackIdRequest(feedback_id=item.feedback_id) for item in reported]
        await manager.acknowledge(ids[1])
        for identifier in ids[2:4]:
            await manager.acknowledge(identifier)
            await manager.mark_handled(identifier)
        await manager.resolve(CloseFeedbackRequest(feedback_id=reported[3].feedback_id))
        await manager.expire(ids[4])
        histories = [
            await runtime.load_history(
                FeedbackHistoryRequest(task="chat", limit_per_deployment=limit)
            )
            for limit in (3, 4, 5)
        ]
        return [item.feedback_id for item in reported], histories

    reported, (three, four, five) = _run(scenario())
    # Newest admissible first: the expired fifth report never counts against the limit.
    assert {item.feedback_id for item in three.observations} == set(reported[1:4])
    assert {item.feedback_id for item in four.observations} == set(reported[:4])
    assert five.observations == four.observations


def test_history_budget_is_enforced_without_partial_results():
    manager = FeedbackManager()
    runtime = _runtime(manager)

    async def scenario():
        for _ in range(3):
            await runtime.report_outcome(_report())
            await runtime.report_outcome(_report(STEADY))
        await _foreign(manager, target_id="chat///chat", category="completion")
        one = await runtime.load_history(
            FeedbackHistoryRequest(task="chat", keys=frozenset({CHAT}), max_observations=3)
        )
        both = await runtime.load_history(FeedbackHistoryRequest(task="chat", max_observations=6))
        with pytest.raises(AGModelSelectError) as exceeded:
            await runtime.load_history(FeedbackHistoryRequest(task="chat", max_observations=5))
        assert exceeded.value.info.code == ErrorCode.LIMIT_EXCEEDED
        return one, both

    one, both = _run(scenario())
    assert len(one.observations) == 3
    # The unreadable record is counted, but it does not use up the budget.
    assert one.invalid_records == 1
    assert len(both.observations) == 6
    for budget in (0, 1_000_001):
        with pytest.raises(ValueError, match="max_observations"):
            FeedbackHistoryRequest(max_observations=budget)


def test_history_is_identical_whatever_the_registration_order():
    manager = FeedbackManager()
    keys = [ModelKey(id=f"model-{number}") for number in range(6)]

    def runtime(order):
        instance = AGModelSelect(RegistrySettings(feedback_manager=manager))
        for key in order:
            instance.register(
                ModelRegistrationRequest(
                    profile=LLMProfile(model_id=key.id, name=key.id), model=key
                )
            )
        return instance

    async def scenario():
        writer = runtime(keys)
        for number, key in enumerate(keys):
            for minute in range(3):
                await writer.report_outcome(
                    _report(key, observed_at=NOW - timedelta(minutes=minute + number))
                )
        forward = await writer.load_history(FeedbackHistoryRequest(task="chat"))
        backward = await runtime(reversed(keys)).load_history(FeedbackHistoryRequest(task="chat"))
        return forward, backward

    forward, backward = _run(scenario())
    assert forward.observations == backward.observations
    assert len(forward.observations) == 18


def test_large_history_loads_within_the_budget():
    manager = FeedbackManager()
    keys = [ModelKey(id=f"model-{number}") for number in range(100)]
    runtime = AGModelSelect(RegistrySettings(feedback_manager=manager))
    for key in keys:
        runtime.register(
            ModelRegistrationRequest(profile=LLMProfile(model_id=key.id, name=key.id), model=key)
        )

    async def scenario():
        for key in keys:
            for minute in range(30):
                await runtime.report_outcome(
                    _report(key, observed_at=NOW - timedelta(minutes=minute))
                )
        limited = await runtime.load_history(
            FeedbackHistoryRequest(task="chat", limit_per_deployment=20, max_observations=2_000)
        )
        with pytest.raises(AGModelSelectError) as exceeded:
            await runtime.load_history(
                FeedbackHistoryRequest(task="chat", limit_per_deployment=20, max_observations=1_999)
            )
        assert exceeded.value.info.code == ErrorCode.LIMIT_EXCEEDED
        return limited

    limited = _run(scenario())
    assert len(limited.observations) == 2_000
    assert {item.key for item in limited.observations} == set(keys)


@settings(max_examples=40, deadline=None)
@given(
    states=lists(sampled_from(["received", "retracted", "expired", "cancelled"]), max_size=12),
    limit=integers(min_value=1, max_value=6),
)
def test_history_keeps_the_latest_admissible_outcomes(states, limit):
    manager = FeedbackManager()
    runtime = _runtime(manager)

    async def scenario():
        admissible = []
        for state in states:
            outcome = await runtime.report_outcome(_report())
            identifier = FeedbackIdRequest(feedback_id=outcome.feedback_id)
            if state == "received":
                admissible.append(outcome.feedback_id)
            elif state == "retracted":
                await runtime.retract_outcome(
                    OutcomeRetractionRequest(feedback_id=outcome.feedback_id)
                )
            elif state == "expired":
                await manager.expire(identifier)
            else:
                await manager.cancel(CloseFeedbackRequest(feedback_id=outcome.feedback_id))
        history = await runtime.load_history(
            FeedbackHistoryRequest(task="chat", limit_per_deployment=limit)
        )
        return admissible, history

    admissible, history = _run(scenario())
    assert {item.feedback_id for item in history.observations} == set(admissible[-limit:])
