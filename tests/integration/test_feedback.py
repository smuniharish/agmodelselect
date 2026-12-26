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


def _foreign(manager, *, target_id, feedback_type="agmodelselect.outcome", payload=None, **extra):
    return manager.submit(
        SubmitFeedbackRequest(
            source=FeedbackSource.SYSTEM,
            category=FeedbackCategory("model_selection"),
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


def test_outcome_idempotency_and_type_conflicts():
    manager = FeedbackManager()
    runtime = _runtime(manager)

    async def scenario():
        first = await runtime.report_outcome(_report(idempotency_key="outcome-1"))
        replay = await runtime.report_outcome(
            _report(outcome="failure", idempotency_key="outcome-1")
        )
        assert replay == first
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
        await _foreign(manager, target_id="chat///chat", idempotency_key="broken")
        with pytest.raises(AGModelSelectError) as rejected:
            await runtime.report_outcome(_report(idempotency_key="broken"))
        assert rejected.value.info.code == ErrorCode.FEEDBACK_REJECTED

    _run(scenario())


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

    async def create(self, feedback):
        if self.failing:
            raise OSError("disk full")
        return await super().create(feedback)

    async def query(self, query):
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
