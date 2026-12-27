import asyncio
from dataclasses import replace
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
    FeedbackStatus,
    FeedbackTarget,
    FeedbackTargetType,
    FeedbackTypeSpec,
    FeedbackValidationError,
    SubmitFeedbackRequest,
)
from feedback_manager.contracts import FeedbackRedactionPolicy
from feedback_manager.storage import InMemoryFeedbackStore
from hypothesis import given, settings
from hypothesis.strategies import integers, lists, sampled_from

from agmodelselect import (
    FEEDBACK_TYPES,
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


def _manager(**config):
    return FeedbackManager(FeedbackManagerConfig(feedback_types=FEEDBACK_TYPES, **config))


def _runtime(manager=None, keys=(CHAT, STEADY)):
    runtime = AGModelSelect(RegistrySettings(feedback_manager=manager))
    for key in keys:
        runtime.register(
            ModelRegistrationRequest(profile=LLMProfile(model_id=key.id, name=key.id), model=key)
        )
    return runtime


def _report(key=CHAT, **fields):
    values = {"key": key, "task": "chat", "outcome": "success", "observed_at": NOW} | fields
    return OutcomeReportRequest.model_validate(values)


def _payload(key, outcome):
    return _report(key, outcome=outcome).model_dump(
        mode="json", exclude={"idempotency_key", "observed_at"}
    )


async def _stored(manager, feedback_id):
    event = await manager.get(FeedbackIdRequest(feedback_id=feedback_id))
    assert event is not None
    return event


class _Planter:
    """Writes records Feedback Manager would refuse for AGModelSelect, into the same store."""

    def __init__(self, store=None):
        store = store or InMemoryFeedbackStore()
        self.manager = _manager(store=store)
        self._raw = FeedbackManager(FeedbackManagerConfig(store=store))

    def plant(
        self,
        *,
        target_id,
        feedback_type="agmodelselect.outcome",
        payload=None,
        category="completion",
        source=FeedbackSource.SYSTEM,
        target_type="agmodelselect.deployment",
        **extra,
    ):
        return self._raw.submit(
            SubmitFeedbackRequest(
                source=FeedbackSource(source),
                category=FeedbackCategory(category),
                feedback_type=feedback_type,
                target=FeedbackTarget(type=FeedbackTargetType(target_type), id=target_id),
                payload=payload or {},
                **extra,
            )
        )


def test_selection_outcomes_round_trip_and_rank_future_selections():
    manager = _manager()
    runtime = _runtime(manager)

    async def scenario():
        result = runtime.select(ModelSelectionRequest(task="chat", evaluated_at=NOW))
        assert result.selected is not None
        assert result.selected.model is CHAT
        record = await runtime.record_selection(
            SelectionRecordRequest(result=result, idempotency_key="selection-1")
        )
        assert record.selected == CHAT
        assert not record.replayed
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
            assert not failure.replayed
            assert failure.observation.selection_id == record.selection_id
            event = await _stored(manager, failure.observation.feedback_id)
            assert event.category == FeedbackCategory.FAILURE
            assert event.observed_at == observed
            assert "observed_at" not in event.payload
            assert event.payload["latency_ms"] == 900
            success = await runtime.report_outcome(
                _report(STEADY, quality=0.8, observed_at=observed, source="evaluator")
            )
            event = await _stored(manager, success.observation.feedback_id)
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


@pytest.mark.parametrize(
    "config",
    [
        {},
        {
            "feedback_types": dict(FEEDBACK_TYPES)
            | {"agmodelselect.outcome": FeedbackTypeSpec(categories=frozenset({"completion"}))}
        },
    ],
    ids=["unregistered", "different-spec"],
)
def test_managers_must_register_the_agmodelselect_feedback_types(config):
    with pytest.raises(AGModelSelectError) as error:
        AGModelSelect(
            RegistrySettings(feedback_manager=FeedbackManager(FeedbackManagerConfig(**config)))
        )
    assert error.value.info.code == ErrorCode.INVALID_CONTRACT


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
    planter = _Planter()
    runtime = _runtime(planter.manager)

    async def scenario():
        first = await runtime.report_outcome(_report(idempotency_key="outcome-1"))
        # A retry may carry a newly generated observation time.
        retry = await runtime.report_outcome(
            _report(idempotency_key="outcome-1", observed_at=NOW + timedelta(seconds=5))
        )
        assert retry.replayed
        assert retry.observation == first.observation
        for changed in (
            {"key": STEADY},
            {"key": ModelKey(id="chat", version="2")},
            {"key": ModelKey(id="chat", deployment="eu")},
            {"task": "code"},
            {"outcome": "failure"},
            {"source": "evaluator"},
            {"quality": 0.2},
            {"latency_ms": 5},
            {"selection_id": uuid4()},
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
        # A record written under the key by something else is never returned as a replay.
        await planter.plant(target_id="chat///chat", idempotency_key="foreign")
        with pytest.raises(AGModelSelectError) as conflict:
            await runtime.report_outcome(_report(idempotency_key="foreign"))
        assert conflict.value.info.code == ErrorCode.CONFLICT
        history = await runtime.load_history(FeedbackHistoryRequest(task="chat"))
        assert [item.feedback_id for item in history.observations] == [
            first.observation.feedback_id
        ]

    _run(scenario())


def test_concurrent_duplicate_reports_store_one_outcome():
    runtime = _runtime()

    async def scenario():
        reports = await asyncio.gather(
            *(runtime.report_outcome(_report(idempotency_key="same")) for _ in range(8))
        )
        assert len({item.observation.feedback_id for item in reports}) == 1
        assert sum(not item.replayed for item in reports) == 1
        return await runtime.load_history(FeedbackHistoryRequest(task="chat"))

    assert len(_run(scenario()).observations) == 1


def test_selection_replays_must_repeat_the_original_decision():
    runtime = _runtime()

    async def scenario():
        result = runtime.select(ModelSelectionRequest(task="chat", evaluated_at=NOW))
        record = await runtime.record_selection(
            SelectionRecordRequest(result=result, idempotency_key="decision")
        )
        # The selection ID derives from the key, so a plain retry is a replay.
        retry = await runtime.record_selection(
            SelectionRecordRequest(result=result, idempotency_key="decision")
        )
        explicit = await runtime.record_selection(
            SelectionRecordRequest(
                result=result, selection_id=record.selection_id, idempotency_key="decision"
            )
        )
        for replay in (retry, explicit):
            assert replay.replayed
            assert replay.model_copy(update={"replayed": False}) == record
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
        unkeyed = SelectionRecordRequest(result=result)
        assert unkeyed.selection_id != SelectionRecordRequest(result=result).selection_id

    _run(scenario())


class _Redaction(FeedbackRedactionPolicy):
    def __init__(self, feedback_type, change):
        self.feedback_type = feedback_type
        self.change = change

    def redact(self, feedback):
        if feedback.feedback_type != self.feedback_type:
            return feedback
        return feedback.model_copy(update={"payload": self.change(dict(feedback.payload))})


def _without(name):
    return lambda payload: {key: value for key, value in payload.items() if key != name}


def _swap_selected(payload):
    steady = {"id": "steady", "version": None, "deployment": None}
    return payload | {"selected": steady, "ranked": [steady, *payload["ranked"][1:]]}


@pytest.mark.parametrize(
    ("feedback_type", "change"),
    [
        ("agmodelselect.selection", _without("selected")),
        ("agmodelselect.selection", _without("strategy")),
        ("agmodelselect.selection", _without("ranked")),
        ("agmodelselect.selection", _without("rejected")),
        ("agmodelselect.selection", _without("feedback_influenced")),
        ("agmodelselect.selection", _swap_selected),
        ("agmodelselect.selection", lambda payload: {"selected": 5}),
        ("agmodelselect.outcome", _without("task")),
        ("agmodelselect.outcome", lambda payload: payload | {"quality": 0.0}),
    ],
    ids=[
        "no-selected",
        "no-strategy",
        "no-ranked",
        "no-rejected",
        "no-feedback-flag",
        "different-decision",
        "malformed",
        "outcome-no-task",
        "outcome-changed-quality",
    ],
)
def test_redaction_that_alters_a_record_is_rejected(feedback_type, change):
    runtime = _runtime(_manager(redaction_policy=_Redaction(feedback_type, change)))
    if feedback_type == "agmodelselect.selection":
        result = runtime.select(ModelSelectionRequest(task="chat"))
        operation = runtime.record_selection(SelectionRecordRequest(result=result))
    else:
        operation = runtime.report_outcome(_report(quality=0.9))
    with pytest.raises(AGModelSelectError) as rejected:
        _run(operation)
    assert rejected.value.info.code == ErrorCode.FEEDBACK_REJECTED
    assert "steady" not in rejected.value.info.message


def test_feedback_types_refuse_inconsistent_records_from_other_writers():
    manager = _manager()
    steady = {"id": "steady", "version": None, "deployment": None}
    selected_but_unranked = {
        "task": "chat",
        "strategy": "balanced",
        "selected": steady,
        "ranked": [],
        "rejected": [],
        "feedback_influenced": False,
    }
    cases = [
        (
            "agmodelselect.selection",
            "model_selection",
            "agmodelselect.selection",
            selected_but_unranked,
        ),
        (
            "agmodelselect.outcome",
            "completion",
            "agmodelselect.deployment",
            _payload(STEADY, "success") | {"quality": 2},
        ),
    ]

    async def scenario():
        for feedback_type, category, target_type, payload in cases:
            with pytest.raises(FeedbackValidationError):
                await manager.submit(
                    SubmitFeedbackRequest(
                        source=FeedbackSource.SYSTEM,
                        category=FeedbackCategory(category),
                        feedback_type=feedback_type,
                        target=FeedbackTarget(type=FeedbackTargetType(target_type), id="x"),
                        payload=payload,
                    )
                )

    _run(scenario())


def test_redaction_that_only_adds_fields_is_accepted():
    marked = lambda payload: payload | {"redacted": True}  # noqa: E731
    runtime = _runtime(_manager(redaction_policy=_Redaction("agmodelselect.selection", marked)))
    result = runtime.select(ModelSelectionRequest(task="chat"))
    assert _run(runtime.record_selection(SelectionRecordRequest(result=result))).selected == CHAT
    runtime = _runtime(_manager(redaction_policy=_Redaction("agmodelselect.outcome", marked)))

    async def scenario():
        receipt = await runtime.report_outcome(_report(quality=0.9))
        assert receipt.observation.quality == 0.9
        return await runtime.load_history(FeedbackHistoryRequest(task="chat"))

    history = _run(scenario())
    assert len(history.observations) == 1
    assert history.invalid_records == 0


class _CorruptingStore(InMemoryFeedbackStore):
    """A faulty custom store that returns something other than what it was given."""

    def __init__(self, change):
        super().__init__()
        self.change = change

    async def create(self, feedback):
        stored = await super().create(feedback)
        return stored.model_copy(update=self.change(stored))


def _target(stored, target_id):
    return {"target": stored.target.model_copy(update={"id": target_id})}


@pytest.mark.parametrize(
    "change",
    [
        lambda stored: {"payload": {"selected": 5}},
        lambda stored: {"payload": dict(stored.payload) | {"task": "code"}},
        lambda stored: _target(stored, str(uuid4())),
        lambda stored: {"feedback_type": "agmodelselect.outcome"},
        lambda stored: {"category": FeedbackCategory.COMPLETION},
        lambda stored: {
            "target": stored.target.model_copy(
                update={"type": FeedbackTargetType("agmodelselect.deployment")}
            )
        },
        lambda stored: {"source": FeedbackSource("human")},
        lambda stored: {"observed_at": stored.observed_at - timedelta(days=1)},
        lambda stored: {"idempotency_key": "someone-else"},
    ],
    ids=[
        "malformed",
        "different-decision",
        "different-selection",
        "wrong-type",
        "wrong-category",
        "wrong-target-type",
        "wrong-source",
        "different-observation-time",
        "different-idempotency-key",
    ],
)
def test_selection_records_a_store_alters_are_rejected(change):
    runtime = _runtime(_manager(store=_CorruptingStore(change)))
    result = runtime.select(ModelSelectionRequest(task="chat", evaluated_at=NOW))
    with pytest.raises(AGModelSelectError) as rejected:
        _run(runtime.record_selection(SelectionRecordRequest(result=result)))
    assert rejected.value.info.code == ErrorCode.FEEDBACK_REJECTED
    assert rejected.value.info.message == "Stored selection record is not valid"


@pytest.mark.parametrize(
    "change",
    [
        lambda stored: {"payload": {"key": "nonsense"}},
        lambda stored: {"category": FeedbackCategory.FAILURE},
        lambda stored: {"feedback_type": "other"},
        lambda stored: _target(stored, "steady///chat"),
        lambda stored: {
            "target": stored.target.model_copy(
                update={"type": FeedbackTargetType("agmodelselect.selection")}
            )
        },
        lambda stored: {"source": FeedbackSource("human")},
        lambda stored: {"observed_at": stored.observed_at - timedelta(days=1)},
        lambda stored: {"idempotency_key": "someone-else"},
        lambda stored: {"payload": dict(stored.payload) | {"selection_id": str(uuid4())}},
        lambda stored: {"payload": dict(stored.payload) | {"task": "code"}},
        lambda stored: {"payload": dict(stored.payload) | {"source": "human"}},
    ],
    ids=[
        "malformed",
        "wrong-category",
        "wrong-type",
        "wrong-target",
        "wrong-target-type",
        "wrong-source",
        "different-observation-time",
        "different-idempotency-key",
        "different-selection",
        "different-task",
        "payload-source",
    ],
)
def test_outcomes_a_store_alters_are_rejected(change):
    runtime = _runtime(_manager(store=_CorruptingStore(change)))
    with pytest.raises(AGModelSelectError) as rejected:
        _run(runtime.report_outcome(_report(selection_id=uuid4())))
    assert rejected.value.info.code == ErrorCode.FEEDBACK_REJECTED
    assert rejected.value.info.message == "Stored feedback is not a valid outcome"


class _ReplayCorruptingStore(InMemoryFeedbackStore):
    """A faulty custom store that alters the record it returns for an idempotency replay."""

    def __init__(self, change):
        super().__init__()
        self.change = change

    async def query(self, query):
        found = await super().query(query)
        if query.idempotency_key is None:
            return found
        return [event.model_copy(update=self.change(event)) for event in found]


@pytest.mark.parametrize(
    "change",
    [
        lambda stored: {"source": FeedbackSource("human")},
        lambda stored: {"target": stored.target.model_copy(update={"id": "steady///chat"})},
        lambda stored: {"category": FeedbackCategory.FAILURE},
    ],
    ids=["wrong-source", "wrong-target", "wrong-category"],
)
def test_replays_a_store_alters_are_never_accepted(change):
    runtime = _runtime(_manager(store=_ReplayCorruptingStore(change)))
    result = runtime.select(ModelSelectionRequest(task="chat", evaluated_at=NOW))

    async def scenario():
        outcome = await runtime.report_outcome(_report(idempotency_key="outcome"))
        selection = await runtime.record_selection(
            SelectionRecordRequest(result=result, idempotency_key="selection")
        )
        assert not outcome.replayed
        assert not selection.replayed
        codes = []
        for operation in (
            runtime.report_outcome(_report(idempotency_key="outcome")),
            runtime.record_selection(
                SelectionRecordRequest(result=result, idempotency_key="selection")
            ),
        ):
            with pytest.raises(AGModelSelectError) as rejected:
                await operation
            codes.append(rejected.value.info.code)
        return codes

    # Feedback Manager compares the replayed envelope with the retry: an idempotency conflict.
    assert _run(scenario()) == [ErrorCode.CONFLICT, ErrorCode.CONFLICT]


def test_outcomes_whose_category_contradicts_the_payload_are_not_evidence():
    planter = _Planter()
    runtime = _runtime(planter.manager)

    async def scenario():
        successes = [await runtime.report_outcome(_report(STEADY)) for _ in range(3)]
        failures = [await runtime.report_outcome(_report(outcome="failure")) for _ in range(3)]
        # Planted records that would make CHAT look perfect and STEADY look broken.
        for _ in range(5):
            await planter.plant(
                target_id="chat///chat", category="failure", payload=_payload(CHAT, "success")
            )
            await planter.plant(
                target_id="steady///chat",
                category="completion",
                payload=_payload(STEADY, "failure"),
            )
        valid = {item.observation.feedback_id for item in (*successes, *failures)}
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
    planter = _Planter()
    manager = planter.manager
    runtime = _runtime(manager)

    async def scenario():
        kept = (await runtime.report_outcome(_report())).observation
        retracted = (await runtime.report_outcome(_report(outcome="failure"))).observation
        expired = (await runtime.report_outcome(_report(outcome="failure"))).observation
        receipt = await runtime.retract_outcome(
            OutcomeRetractionRequest(feedback_id=retracted.feedback_id, reason="reported_twice")
        )
        assert receipt.feedback_id == retracted.feedback_id
        await manager.expire(FeedbackIdRequest(feedback_id=expired.feedback_id))
        await planter.plant(target_id="chat///chat", feedback_type="other")
        await planter.plant(target_id="chat///chat", payload={"key": "nonsense"})
        await planter.plant(
            target_id="chat///chat", payload=_payload(STEADY, "success"), observed_at=NOW
        )
        return kept, await runtime.load_history(FeedbackHistoryRequest(task="chat"))

    kept, history = _run(scenario())
    assert [item.feedback_id for item in history.observations] == [kept.feedback_id]
    # The query skips other feedback types; malformed and mismatched outcomes are counted.
    assert history.invalid_records == 2


def test_retraction_errors_are_explicit():
    manager = _manager()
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
        resolved = (await runtime.report_outcome(_report())).observation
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
        self.foreign_groups = False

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

    async def query_grouped(self, request):
        groups = await super().query_grouped(request)
        return {"elsewhere": ()} if self.foreign_groups else groups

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
    runtime = _runtime(_manager(store=store))

    async def scenario():
        outcome = (await runtime.report_outcome(_report())).observation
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
        store.queries_before_failure = None
        store.foreign_groups = True
        with pytest.raises(AGModelSelectError) as error:
            await runtime.load_history(FeedbackHistoryRequest(task="chat"))
        assert error.value.info.code == ErrorCode.FEEDBACK_UNAVAILABLE

    _run(scenario())


def test_inadmissible_newer_records_never_displace_older_valid_outcomes():
    manager = _manager()
    runtime = _runtime(manager)

    async def report(**fields):
        return (await runtime.report_outcome(_report(**fields))).observation.feedback_id

    async def scenario():
        valid = {await report(quality=0.9), await report(outcome="failure")}
        for _ in range(3):
            await runtime.retract_outcome(
                OutcomeRetractionRequest(feedback_id=await report(outcome="failure"))
            )
            await manager.expire(FeedbackIdRequest(feedback_id=await report(outcome="failure")))
            await manager.cancel(CloseFeedbackRequest(feedback_id=await report(outcome="failure")))
        limited = await runtime.load_history(
            FeedbackHistoryRequest(task="chat", limit_per_deployment=2)
        )
        larger = await runtime.load_history(
            FeedbackHistoryRequest(task="chat", limit_per_deployment=50)
        )
        return valid, limited, larger

    valid, limited, larger = _run(scenario())
    assert {item.feedback_id for item in limited.observations} == valid
    assert {item.feedback_id for item in larger.observations} == valid


def test_every_admissible_lifecycle_state_is_evidence_up_to_the_limit():
    manager = _manager()
    runtime = _runtime(manager)

    async def scenario():
        reported = [(await runtime.report_outcome(_report())).observation for _ in range(5)]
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
    planter = _Planter()
    runtime = _runtime(planter.manager)

    async def scenario():
        for _ in range(3):
            await runtime.report_outcome(_report())
            await runtime.report_outcome(_report(STEADY))
        await planter.plant(target_id="chat///chat")
        one = await runtime.load_history(
            FeedbackHistoryRequest(task="chat", keys=frozenset({CHAT}), max_records=4)
        )
        both = await runtime.load_history(FeedbackHistoryRequest(task="chat", max_records=7))
        for budget, keys in ((3, frozenset({CHAT})), (6, frozenset())):
            # The unreadable record is read too, so it uses up the budget.
            with pytest.raises(AGModelSelectError) as exceeded:
                await runtime.load_history(
                    FeedbackHistoryRequest(task="chat", keys=keys, max_records=budget)
                )
            assert exceeded.value.info.code == ErrorCode.LIMIT_EXCEEDED
        return one, both

    one, both = _run(scenario())
    assert len(one.observations) == 3
    assert one.invalid_records == 1
    assert len(both.observations) == 6
    assert both.invalid_records == 1
    for budget in (0, 1_000_001):
        with pytest.raises(ValueError, match="max_records"):
            FeedbackHistoryRequest(max_records=budget)


def test_history_is_identical_whatever_the_registration_order():
    manager = _manager()
    keys = [ModelKey(id=f"model-{number}") for number in range(6)]

    async def scenario():
        writer = _runtime(manager, keys)
        for number, key in enumerate(keys):
            for minute in range(3):
                await writer.report_outcome(
                    _report(key, observed_at=NOW - timedelta(minutes=minute + number))
                )
        forward = await writer.load_history(FeedbackHistoryRequest(task="chat"))
        backward = await _runtime(manager, keys[::-1]).load_history(
            FeedbackHistoryRequest(task="chat")
        )
        return forward, backward

    forward, backward = _run(scenario())
    assert forward.observations == backward.observations
    assert len(forward.observations) == 18


class _CountingStore(InMemoryFeedbackStore):
    def __init__(self):
        super().__init__()
        self.grouped_sizes = []

    async def query_grouped(self, request):
        self.grouped_sizes.append(len(request.target_ids))
        return await super().query_grouped(request)


def test_large_registries_are_read_in_bounded_grouped_queries():
    store = _CountingStore()
    keys = [ModelKey(id=f"model-{number:04}") for number in range(1_001)]
    runtime = _runtime(_manager(store=store), keys)

    async def scenario():
        for key in (keys[0], keys[-1]):
            await runtime.report_outcome(_report(key))
        return await runtime.load_history(
            FeedbackHistoryRequest(task="chat", limit_per_deployment=100)
        )

    history = _run(scenario())
    # The default budget of 100,000 records fits 1,000 deployments read 100 records each.
    assert store.grouped_sizes == [1_000, 1]
    assert [item.key for item in history.observations] == [keys[0], keys[-1]]


def test_large_history_loads_within_the_budget():
    keys = [ModelKey(id=f"model-{number}") for number in range(100)]
    runtime = _runtime(_manager(), keys)

    async def scenario():
        for key in keys:
            for minute in range(30):
                await runtime.report_outcome(
                    _report(key, observed_at=NOW - timedelta(minutes=minute))
                )
        limited = await runtime.load_history(
            FeedbackHistoryRequest(task="chat", limit_per_deployment=20, max_records=2_000)
        )
        with pytest.raises(AGModelSelectError) as exceeded:
            await runtime.load_history(
                FeedbackHistoryRequest(task="chat", limit_per_deployment=20, max_records=1_999)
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
    manager = _manager()
    runtime = _runtime(manager)

    async def scenario():
        admissible = []
        for state in states:
            feedback_id = (await runtime.report_outcome(_report())).observation.feedback_id
            if state == "received":
                admissible.append(feedback_id)
            elif state == "retracted":
                await runtime.retract_outcome(OutcomeRetractionRequest(feedback_id=feedback_id))
            elif state == "expired":
                await manager.expire(FeedbackIdRequest(feedback_id=feedback_id))
            else:
                await manager.cancel(CloseFeedbackRequest(feedback_id=feedback_id))
        history = await runtime.load_history(
            FeedbackHistoryRequest(task="chat", limit_per_deployment=limit)
        )
        return admissible, history

    admissible, history = _run(scenario())
    assert {item.feedback_id for item in history.observations} == set(admissible[-limit:])


class _ReadingStore(InMemoryFeedbackStore):
    """Counts every record returned for history and can misbehave like a faulty custom store."""

    def __init__(self, change=None, ignore_limit=False):
        super().__init__()
        self.change = change
        self.ignore_limit = ignore_limit
        self.returned = 0

    async def query_grouped(self, request):
        if self.ignore_limit:
            request = replace(request, limit_per_target=10_000)
        groups = await super().query_grouped(request)
        self.returned += sum(len(events) for events in groups.values())
        if self.change is None:
            return groups
        return {
            target: [self.change(event) for event in events] for target, events in groups.items()
        }


async def _seed(runtime, key=CHAT, count=1, start=0):
    """Report ``count`` valid outcomes, observed one minute apart, oldest first."""
    reported = []
    for number in range(start, start + count):
        receipt = await runtime.report_outcome(
            _report(key, observed_at=NOW - timedelta(hours=1) + timedelta(minutes=number))
        )
        reported.append(receipt.observation.feedback_id)
    return reported


_INVALID = {
    "category": {"category": "failure", "payload": _payload(CHAT, "success")},
    "outcome-category": {"category": "model_selection", "payload": _payload(CHAT, "success")},
    "target-id": {"payload": _payload(STEADY, "success")},
    "source": {"source": "evaluator", "payload": _payload(CHAT, "success")},
    "malformed": {"payload": {"key": "nonsense"}},
}


@pytest.mark.parametrize("kind", list(_INVALID))
def test_a_newer_invalid_record_never_hides_an_older_valid_outcome(kind):
    planter = _Planter()
    runtime = _runtime(planter.manager)

    async def scenario():
        valid = await _seed(runtime)
        await planter.plant(target_id="chat///chat", **_INVALID[kind])
        history = await runtime.load_history(
            FeedbackHistoryRequest(task="chat", limit_per_deployment=1)
        )
        return valid, history

    valid, history = _run(scenario())
    assert [item.feedback_id for item in history.observations] == valid
    assert history.invalid_records == 1


def test_records_for_another_target_type_are_never_read():
    planter = _Planter()
    runtime = _runtime(planter.manager)

    async def scenario():
        valid = await _seed(runtime)
        await planter.plant(
            target_id="chat///chat",
            target_type="agmodelselect.selection",
            payload=_payload(CHAT, "success"),
            source="application",
        )
        return valid, await runtime.load_history(
            FeedbackHistoryRequest(task="chat", limit_per_deployment=1)
        )

    valid, history = _run(scenario())
    assert [item.feedback_id for item in history.observations] == valid
    assert history.invalid_records == 0


def _naive_time(event):
    return {"observed_at": event.observed_or_created_at.replace(tzinfo=None)}


@pytest.mark.parametrize(
    "change",
    [
        _naive_time,
        lambda event: {"status": FeedbackStatus.REJECTED},
        lambda event: {"feedback_type": "other"},
        lambda event: {"target": event.target.model_copy(update={"id": "steady///chat"})},
        lambda event: {"source": FeedbackSource("human")},
    ],
    ids=["naive-timestamp", "inadmissible-status", "wrong-type", "wrong-target", "wrong-source"],
)
def test_records_a_store_alters_are_checked_again_on_read(change):
    newest = {}

    def corrupt(event):
        return event.model_copy(update=change(event)) if event.feedback_id in newest else event

    runtime = _runtime(_manager(store=_ReadingStore(corrupt)))

    async def scenario():
        valid = await _seed(runtime, count=2)
        newest[valid[-1]] = True
        return valid, await runtime.load_history(
            FeedbackHistoryRequest(task="chat", limit_per_deployment=1)
        )

    valid, history = _run(scenario())
    # The corrupted newest record is counted, and the older valid outcome takes its place.
    assert [item.feedback_id for item in history.observations] == valid[:1]
    assert history.invalid_records == 1


def _bury(planter, runtime, keys, invalid):
    """Each key gets two older valid outcomes under ``invalid`` newer invalid records."""

    async def scenario():
        valid = {}
        for key in keys:
            valid[key] = await _seed(runtime, key, count=2)
            for _ in range(invalid):
                await planter.plant(target_id=f"{key.id}///chat", payload={"key": "nonsense"})
        return valid

    return scenario()


def test_invalid_records_in_every_deployment_are_read_past_within_the_budget():
    store = _CountingStore()
    planter = _Planter(store)
    runtime = _runtime(planter.manager)
    valid = _run(_bury(planter, runtime, (CHAT, STEADY), invalid=3))
    history = _run(
        runtime.load_history(FeedbackHistoryRequest(task="chat", limit_per_deployment=2))
    )
    assert {item.feedback_id for item in history.observations} == {
        *valid[CHAT],
        *valid[STEADY],
    }
    assert history.invalid_records == 6
    # Each read that held too few valid outcomes was repeated with twice the limit: 2, 4, 8.
    assert store.grouped_sizes == [2, 2, 2]


def test_reading_past_invalid_records_fails_explicitly_when_the_budget_runs_out():
    planter = _Planter()
    runtime = _runtime(planter.manager)
    _run(_bury(planter, runtime, (CHAT,), invalid=3))

    def load(budget):
        request = FeedbackHistoryRequest(
            task="chat", keys=frozenset({CHAT}), limit_per_deployment=2, max_records=budget
        )
        return _run(runtime.load_history(request))

    # Reads of 2, then 4, then all 5 records: 11 records in total.
    assert len(load(11).observations) == 2
    with pytest.raises(AGModelSelectError) as exceeded:
        load(10)
    assert exceeded.value.info.code == ErrorCode.LIMIT_EXCEEDED
    assert "max_records" in exceeded.value.info.message


@pytest.mark.parametrize(("budget", "fits"), [(6, True), (5, False)])
@pytest.mark.parametrize("limit", [3, 1_000])
def test_a_budget_reached_exactly_fits_and_one_more_record_does_not(budget, fits, limit):
    store = _ReadingStore()
    runtime = _runtime(_manager(store=store))

    async def scenario():
        for key in (CHAT, STEADY):
            await _seed(runtime, key, count=3)
        return await runtime.load_history(
            FeedbackHistoryRequest(task="chat", limit_per_deployment=limit, max_records=budget)
        )

    if fits:
        assert len(_run(scenario()).observations) == 6
    else:
        with pytest.raises(AGModelSelectError) as exceeded:
            _run(scenario())
        assert exceeded.value.info.code == ErrorCode.LIMIT_EXCEEDED
    # At most one record beyond the budget is ever read, to tell a fit from an overflow.
    assert store.returned <= budget + 1


def test_a_small_budget_reads_a_large_registry_without_exceeding_it():
    store = _ReadingStore()
    keys = [ModelKey(id=f"model-{number:04}") for number in range(1_500)]
    runtime = _runtime(_manager(store=store), keys)

    async def scenario():
        for key in (keys[0], keys[-1]):
            await _seed(runtime, key, count=2)
        empty = await runtime.load_history(FeedbackHistoryRequest(task="code", max_records=1))
        fits = await runtime.load_history(FeedbackHistoryRequest(task="chat", max_records=4))
        with pytest.raises(AGModelSelectError) as exceeded:
            await runtime.load_history(FeedbackHistoryRequest(task="chat", max_records=3))
        assert exceeded.value.info.code == ErrorCode.LIMIT_EXCEEDED
        return empty, fits

    empty, fits = _run(scenario())
    assert empty.observations == ()
    assert [item.key for item in fits.observations] == [keys[0]] * 2 + [keys[-1]] * 2
    assert store.returned <= 4 + 4


def test_grouped_queries_shrink_with_the_budget_left():
    store = _CountingStore()
    keys = [ModelKey(id=f"model-{number:02}") for number in range(30)]
    runtime = _runtime(_manager(store=store), keys)

    async def scenario():
        for key in keys:
            await _seed(runtime, key, count=2)
        return await runtime.load_history(
            FeedbackHistoryRequest(task="chat", limit_per_deployment=4, max_records=60)
        )

    history = _run(scenario())
    assert len(history.observations) == 60
    # Each query asks for at most the budget left: 60 // 4, then 30 // 4, and so on.
    assert store.grouped_sizes == [15, 7, 4, 2, 1, 1]


def test_a_store_returning_more_than_requested_is_refused():
    runtime = _runtime(_manager(store=_ReadingStore(ignore_limit=True)))

    async def scenario():
        await _seed(runtime, count=3)
        with pytest.raises(AGModelSelectError) as error:
            await runtime.load_history(FeedbackHistoryRequest(task="chat", limit_per_deployment=2))
        return error.value.info

    info = _run(scenario())
    assert info.code == ErrorCode.FEEDBACK_UNAVAILABLE
    assert info.message == "Feedback store returned records out of scope"


def test_a_large_history_is_refused_without_reading_it_all():
    store = _ReadingStore()
    keys = [ModelKey(id=f"model-{number:02}") for number in range(20)]
    runtime = _runtime(_manager(store=store), keys)

    async def scenario():
        for key in keys:
            await _seed(runtime, key, count=100)
        with pytest.raises(AGModelSelectError) as exceeded:
            await runtime.load_history(FeedbackHistoryRequest(task="chat", max_records=500))
        return exceeded.value.info.code

    assert _run(scenario()) == ErrorCode.LIMIT_EXCEEDED
    # 2,000 records are stored; only the budget, plus one record, was ever read.
    assert store.returned <= 501


@settings(max_examples=40, deadline=None)
@given(
    histories=lists(lists(sampled_from(["valid", "invalid"]), max_size=6), min_size=1, max_size=4),
    limit=integers(min_value=1, max_value=4),
    budget=integers(min_value=1, max_value=30),
)
def test_history_is_complete_or_refused_and_never_reads_past_the_budget(histories, limit, budget):
    store = _ReadingStore()
    planter = _Planter(store)
    keys = [ModelKey(id=f"model-{number}") for number in range(len(histories))]
    runtime = _runtime(planter.manager, keys)

    async def scenario():
        for key, records in zip(keys, histories, strict=True):
            for number, record in enumerate(records):
                if record == "valid":
                    await _seed(runtime, key, start=number)
                else:
                    await planter.plant(target_id=f"{key.id}///chat", payload={"key": "x"})
        complete = await runtime.load_history(
            FeedbackHistoryRequest(task="chat", limit_per_deployment=limit)
        )
        store.returned = 0
        try:
            bounded = await runtime.load_history(
                FeedbackHistoryRequest(task="chat", limit_per_deployment=limit, max_records=budget)
            )
        except AGModelSelectError as error:
            bounded = error.info.code
        return complete, bounded

    complete, bounded = _run(scenario())
    assert store.returned <= budget + 1
    if bounded == ErrorCode.LIMIT_EXCEEDED:
        # Doubling re-reads less than twice what it already read, so 3x every record always fits.
        assert budget < 3 * sum(len(records) for records in histories)
    else:
        assert bounded.observations == complete.observations
        assert bounded.invalid_records == complete.invalid_records
