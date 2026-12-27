import asyncio
from datetime import UTC, datetime

import pytest
from feedback_manager import (
    FeedbackCategory,
    FeedbackIdRequest,
    FeedbackManager,
    FeedbackManagerConfig,
    FeedbackSource,
    FeedbackTarget,
    FeedbackTargetType,
    SubmitFeedbackRequest,
)
from feedback_manager.learning import (
    LearningAction,
    LearningDisposition,
    LearnWeaveFeedbackBridge,
    LearnWeaveFeedbackBridgeConfig,
    MapFeedbackRequest,
    SyncFeedbackRequest,
)
from feedback_manager.policies import FailurePolicy
from learnweave import LearnWeave, Scope
from learnweave.experiences import ListExperiencesRequest

from agmodelselect import (
    AGModelSelect,
    FeedbackHistoryRequest,
    HistoricalFeedback,
    LLMProfile,
    ModelKey,
    ModelRegistrationRequest,
    ModelSelectionRequest,
    OutcomeReportRequest,
    OutcomeRetractionRequest,
    RegistrySettings,
    SelectionRecordRequest,
)
from agmodelselect.learning import OutcomeExperienceMapper, OutcomeScopeConfig, OutcomeScopeResolver

NOW = datetime.now(UTC)
CHAT = ModelKey(id="chat", version="2")
RESOLVER = OutcomeScopeResolver(OutcomeScopeConfig(tenant_id="acme"))
MAPPER = OutcomeExperienceMapper()


def _runtime(manager):
    runtime = AGModelSelect(RegistrySettings(feedback_manager=manager))
    runtime.register(
        ModelRegistrationRequest(
            profile=LLMProfile(model_id=CHAT.id, version=CHAT.version, name="Chat"), model=CHAT
        )
    )
    return runtime


def _report(**fields):
    values = {"key": CHAT, "task": "chat", "outcome": "success", "observed_at": NOW} | fields
    return OutcomeReportRequest.model_validate(values)


def _scope(suffix):
    return Scope(tenant_id="acme", namespace=f"agmodelselect:{suffix}")


async def _experiences(learnweave, suffix):
    return await learnweave.experiences.list(ListExperiencesRequest(scope=_scope(suffix)))


def test_outcomes_become_task_scoped_experiences_only_when_the_bridge_is_subscribed():
    async def scenario():
        async with LearnWeave() as learnweave:
            manager = FeedbackManager()
            runtime = _runtime(manager)
            # Before the application subscribes the bridge, nothing is learned.
            await runtime.report_outcome(_report())
            assert await _experiences(learnweave, "task:chat") == ()
            manager.subscribe(
                LearnWeaveFeedbackBridge(
                    LearnWeaveFeedbackBridgeConfig(
                        learnweave=learnweave, scope_resolver=RESOLVER, mapper=MAPPER
                    )
                )
            )
            outcome = await runtime.report_outcome(_report(outcome="failure"))
            await runtime.report_outcome(_report(task="code"))
            await runtime.report_outcome(_report(task=None))
            await runtime.record_selection(
                SelectionRecordRequest(result=runtime.select(ModelSelectionRequest(task="chat")))
            )
            (chat,) = await _experiences(learnweave, "task:chat")
            assert len(await _experiences(learnweave, "task:code")) == 1
            assert len(await _experiences(learnweave, "untasked")) == 1
            experience = chat.experience
            assert experience.external_id == str(outcome.feedback_id)
            assert experience.provenance.reference == f"feedback:{outcome.feedback_id}"
            assert experience.payload["target_id"] == "chat/2//chat"
            assert experience.occurred_at == NOW
            assert chat.outcome is not None
            assert chat.outcome.status == "failure"
            await runtime.retract_outcome(OutcomeRetractionRequest(feedback_id=outcome.feedback_id))
            assert await _experiences(learnweave, "task:chat") == ()

    asyncio.run(scenario())


def test_selection_records_and_contradictory_outcomes_are_quarantined():
    async def scenario():
        async with LearnWeave() as learnweave:
            manager = FeedbackManager()
            bridge = LearnWeaveFeedbackBridge(
                LearnWeaveFeedbackBridgeConfig(
                    learnweave=learnweave, scope_resolver=RESOLVER, mapper=MAPPER
                )
            )
            runtime = _runtime(manager)
            selection = await runtime.record_selection(
                SelectionRecordRequest(result=runtime.select(ModelSelectionRequest(task="chat")))
            )
            outcome = await runtime.report_outcome(_report())
            contradictory = await manager.submit(
                SubmitFeedbackRequest(
                    source=FeedbackSource("application"),
                    category=FeedbackCategory.FAILURE,
                    feedback_type="agmodelselect.outcome",
                    target=FeedbackTarget(
                        type=FeedbackTargetType("agmodelselect.deployment"), id="chat/2//chat"
                    ),
                    payload=_report().model_dump(
                        mode="json", exclude={"idempotency_key", "observed_at"}
                    ),
                )
            )
            long_task = await runtime.report_outcome(_report(task="t" * 120))
            results = {}
            for name, feedback_id in (
                ("selection", selection.feedback_id),
                ("outcome", outcome.feedback_id),
                ("contradictory", contradictory.feedback_id),
                ("long_task", long_task.feedback_id),
            ):
                event = await manager.get(FeedbackIdRequest(feedback_id=feedback_id))
                assert event is not None
                results[name] = await bridge.sync(SyncFeedbackRequest(feedback=event))
                if name in ("selection", "contradictory"):
                    ignored = MAPPER.map(MapFeedbackRequest(feedback=event, scope=_scope("x")))
                    assert ignored.disposition == LearningDisposition.IGNORE
            return results

    results = asyncio.run(scenario())
    assert results["outcome"].action == LearningAction.INGESTED
    assert results["outcome"].scope == _scope("task:chat")
    for name in ("selection", "contradictory", "long_task"):
        assert results[name].action == LearningAction.QUARANTINED


def test_learning_failures_never_break_feedback_or_selection():
    async def scenario():
        learnweave = LearnWeave()  # never opened, so every ingest fails
        manager = FeedbackManager(FeedbackManagerConfig(failure_policy=FailurePolicy()))
        manager.subscribe(
            LearnWeaveFeedbackBridge(
                LearnWeaveFeedbackBridgeConfig(
                    learnweave=learnweave, scope_resolver=RESOLVER, mapper=MAPPER
                )
            )
        )
        runtime = _runtime(manager)
        for _ in range(3):
            await runtime.report_outcome(_report())
        history = await runtime.load_history(FeedbackHistoryRequest(task="chat"))
        return runtime, history

    runtime, history = asyncio.run(scenario())
    assert len(history.observations) == 3
    request = ModelSelectionRequest(task="chat", history=HistoricalFeedback(history=history))
    assert runtime.select(request).selected is not None


@pytest.mark.parametrize("field", ["tenant_id", "namespace"])
def test_scope_configuration_is_validated(field):
    with pytest.raises(ValueError, match=field):
        OutcomeScopeConfig.model_validate({"tenant_id": "acme", field: "not valid"})
