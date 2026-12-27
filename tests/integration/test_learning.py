import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from feedback_manager import FeedbackIdRequest, FeedbackManager, FeedbackManagerConfig
from feedback_manager.learning import (
    LearnedKnowledgeReader,
    LearnedKnowledgeReaderConfig,
    LearnedKnowledgeRequest,
    LearningAction,
    LearnWeaveFeedbackBridge,
    LearnWeaveFeedbackBridgeConfig,
    SyncFeedbackRequest,
)
from feedback_manager.policies import FailurePolicy
from learnweave import LearnWeave, Scope
from learnweave.experiences import ListExperiencesRequest
from learnweave.governance import ReviewDecision, ReviewKnowledgeRequest
from learnweave.knowledge import KnowledgeStatus, ListKnowledgeRequest
from learnweave.orchestration import RunLearningRequest

from agmodelselect import (
    FEEDBACK_TYPES,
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
from agmodelselect.learning import OutcomeLearningConfig, outcome_learning

NOW = datetime.now(UTC)
CHAT = ModelKey(id="chat", version="2")
OTHER = ModelKey(id="other")
LEARNING = outcome_learning(OutcomeLearningConfig(tenant_id="acme"))


def _manager(**config):
    return FeedbackManager(FeedbackManagerConfig(feedback_types=FEEDBACK_TYPES, **config))


def _runtime(manager):
    runtime = AGModelSelect(RegistrySettings(feedback_manager=manager))
    for key in (CHAT, OTHER):
        runtime.register(
            ModelRegistrationRequest(
                profile=LLMProfile(model_id=key.id, version=key.version, name=key.id), model=key
            )
        )
    return runtime


def _bridge(learnweave):
    return LearnWeaveFeedbackBridge(
        LearnWeaveFeedbackBridgeConfig(
            learnweave=learnweave, scope_resolver=LEARNING.scope_resolver, mapper=LEARNING.mapper
        )
    )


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
            manager = _manager()
            runtime = _runtime(manager)
            # Before the application subscribes the bridge, nothing is learned.
            await runtime.report_outcome(_report())
            assert await _experiences(learnweave, "task:chat") == ()
            manager.subscribe(_bridge(learnweave))
            receipt = await runtime.report_outcome(
                _report(outcome="failure", latency_ms=900, source="evaluator")
            )
            await runtime.report_outcome(_report(task="code"))
            await runtime.report_outcome(_report(task=None))
            await runtime.record_selection(
                SelectionRecordRequest(result=runtime.select(ModelSelectionRequest(task="chat")))
            )
            (chat,) = await _experiences(learnweave, "task:chat")
            assert len(await _experiences(learnweave, "task:code")) == 1
            assert len(await _experiences(learnweave, "untasked")) == 1
            feedback_id = receipt.observation.feedback_id
            experience = chat.experience
            assert experience.external_id == str(feedback_id)
            assert experience.provenance.reference == f"feedback:{feedback_id}"
            assert experience.context["subject"] == "chat/2//chat"
            assert experience.context["task"] == "chat"
            assert experience.context["source"] == "evaluator"
            assert experience.occurred_at == NOW
            assert chat.outcome is not None
            assert chat.outcome.status == "failure"
            assert {metric.name: metric.value for metric in chat.outcome.metrics} == {
                "confidence": 1.0,
                "latency_ms": 900.0,
            }
            await runtime.retract_outcome(OutcomeRetractionRequest(feedback_id=feedback_id))
            assert await _experiences(learnweave, "task:chat") == ()

    asyncio.run(scenario())


def test_selection_records_and_unscopable_tasks_are_quarantined():
    async def scenario():
        async with LearnWeave() as learnweave:
            manager = _manager()
            bridge = _bridge(learnweave)
            runtime = _runtime(manager)
            selection = await runtime.record_selection(
                SelectionRecordRequest(result=runtime.select(ModelSelectionRequest(task="chat")))
            )
            results = {}
            for name, feedback_id in (
                ("selection", selection.feedback_id),
                ("outcome", (await runtime.report_outcome(_report())).observation.feedback_id),
                (
                    "colon_task",
                    (await runtime.report_outcome(_report(task="a:b"))).observation.feedback_id,
                ),
                (
                    "long_task",
                    (await runtime.report_outcome(_report(task="t" * 120))).observation.feedback_id,
                ),
            ):
                event = await manager.get(FeedbackIdRequest(feedback_id=feedback_id))
                assert event is not None
                results[name] = await bridge.sync(SyncFeedbackRequest(feedback=event))
            return results

    results = asyncio.run(scenario())
    assert results["outcome"].action == LearningAction.INGESTED
    assert results["outcome"].scope == _scope("task:chat")
    for name in ("selection", "colon_task", "long_task"):
        assert results[name].action == LearningAction.QUARANTINED


def test_reviewed_knowledge_is_read_by_outcome_subject():
    async def scenario():
        async with LearnWeave() as learnweave:
            manager = _manager()
            manager.subscribe(_bridge(learnweave))
            runtime = _runtime(manager)
            for run in range(20):
                # LearnWeave only promotes knowledge corroborated by independent sources.
                common = {
                    "observed_at": NOW - timedelta(minutes=run),
                    "source": ("application", "evaluator", "human", "external")[run % 4],
                }
                await runtime.report_outcome(_report(quality=0.9, **common))
                await runtime.report_outcome(
                    _report(key=OTHER, outcome="success" if run % 5 == 0 else "failure", **common)
                )
            scope = _scope("task:chat")
            await learnweave.learning.run(RunLearningRequest(scope=scope))
            pending = ListKnowledgeRequest(
                scope=scope, statuses=frozenset({KnowledgeStatus.PENDING_REVIEW})
            )
            for artifact in await learnweave.knowledge.list(pending):
                await learnweave.governance.review(
                    ReviewKnowledgeRequest(
                        scope=scope,
                        artifact_id=artifact.id,
                        expected_version=artifact.version,
                        decision=ReviewDecision.APPROVE,
                        reason="Matches the evaluation report.",
                        principal="ml-lead",
                    )
                )
            reader = LearnedKnowledgeReader(LearnedKnowledgeReaderConfig(learnweave=learnweave))
            return await reader.learned(
                LearnedKnowledgeRequest(
                    tenant_id="acme",
                    namespace=scope.namespace,
                    subjects=frozenset({"chat/2//chat", "other///chat"}),
                )
            )

    learned = asyncio.run(scenario())
    subjects = {item.subject: item.knowledge for item in learned.subjects}
    assert {item.knowledge_type for item in subjects["chat/2//chat"]} >= {"success"}
    assert {item.knowledge_type for item in subjects["other///chat"]} >= {"failure"}


def test_learning_failures_never_break_feedback_or_selection():
    async def scenario():
        learnweave = LearnWeave()  # never opened, so every ingest fails
        manager = _manager(failure_policy=FailurePolicy())
        manager.subscribe(_bridge(learnweave))
        runtime = _runtime(manager)
        for _ in range(3):
            await runtime.report_outcome(_report())
        history = await runtime.load_history(FeedbackHistoryRequest(task="chat"))
        return runtime, history

    runtime, history = asyncio.run(scenario())
    assert len(history.observations) == 3
    request = ModelSelectionRequest(task="chat", history=HistoricalFeedback(history=history))
    assert runtime.select(request).selected is not None


@pytest.mark.parametrize(("field", "value"), [("tenant_id", "not valid"), ("namespace", "n" * 65)])
def test_learning_configuration_is_validated(field, value):
    with pytest.raises(ValueError, match=field):
        OutcomeLearningConfig.model_validate({"tenant_id": "acme", field: value})
