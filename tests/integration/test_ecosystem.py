import asyncio
from uuid import UUID

import pytest
from agxai import XAIRuntime
from feedback_manager import (
    CloseFeedbackRequest,
    FeedbackIdRequest,
    FeedbackManager,
    FeedbackTarget,
    SubmitFeedbackRequest,
)
from resourcera import ResourceConfig, ResourceManager, Scope, WorkloadRequirements
from sufficiency_engine import AssessmentRequest, EngineDependencies, SufficiencyEngine

from agmodelselect import (
    AGModelSelectError,
    Category,
    ErrorCode,
    EvaluationMetric,
    EvidenceSource,
    LanguageInput,
    LanguageOutput,
    Metric,
    MetricRequest,
    ModelDescriptor,
    ModelExecutionRequest,
    ModelKey,
    ModelRecord,
    ModelRegistrationRequest,
    ModelRequirements,
    ModelRuntime,
    ModelSelectionRequest,
    SelectionPolicy,
    Strategy,
)
from agmodelselect.integrations.ecosystem import (
    MODEL_TARGET_TYPE,
    QUALITY_CATEGORY,
    AgxaiSelectionAuditRequest,
    FeedbackQualityConfig,
    FeedbackQualityEvaluator,
    FeedbackRefreshRequest,
    ModelQualityFeedbackRequest,
    ResourceExecutionRequest,
    TaskReadinessRequest,
    assess_task_readiness,
    execute_with_resources,
    record_selection,
)


class Echo:
    def generate(self, request: LanguageInput) -> LanguageOutput:
        return LanguageOutput(text=request.prompt)


def _record(key: ModelKey) -> ModelRecord:
    return ModelRecord(
        descriptor=ModelDescriptor(key=key, name=key.id, category=Category.LANGUAGE),
        lifecycle="registered",
    )


async def _resolve(manager: FeedbackManager, feedback_id: UUID) -> None:
    await manager.acknowledge(FeedbackIdRequest(feedback_id=feedback_id))
    await manager.mark_handled(FeedbackIdRequest(feedback_id=feedback_id))
    await manager.resolve(CloseFeedbackRequest(feedback_id=feedback_id))


def register(runtime: ModelRuntime, key: ModelKey, *, quality: float | None = None) -> None:
    metrics = (
        (EvaluationMetric(metric=Metric.QUALITY, value=quality, source=EvidenceSource.DECLARED),)
        if quality is not None
        else ()
    )
    runtime.register(
        ModelRegistrationRequest(
            descriptor=ModelDescriptor(
                key=key,
                name=key.id,
                category=Category.LANGUAGE,
                metrics=metrics,
            ),
            model=Echo(),
        )
    )


def test_agxai_records_selection_evidence_and_explains_decision():
    async def scenario() -> None:
        runtime = ModelRuntime()
        register(runtime, ModelKey(id="small"), quality=0.7)
        register(runtime, ModelKey(id="large"), quality=0.9)
        selection = runtime.select(
            ModelSelectionRequest(policy=SelectionPolicy(strategy=Strategy.QUALITY))
        )
        audit_runtime = XAIRuntime()
        try:
            audit = await record_selection(
                AgxaiSelectionAuditRequest(runtime=audit_runtime, selection=selection)
            )
            assert audit.run_id
            assert len(audit.evidence_ids) == 2
            assert "large" in audit.explanation.summary
        finally:
            await audit_runtime.close()

    asyncio.run(scenario())


def test_feedback_manager_resolved_ratings_become_measured_quality():
    async def scenario() -> None:
        manager = FeedbackManager()
        evaluator = FeedbackQualityEvaluator(FeedbackQualityConfig(manager=manager))
        event = await evaluator.submit(
            ModelQualityFeedbackRequest(key=ModelKey(id="rated"), score=0.8)
        )
        assert (await evaluator.refresh(FeedbackRefreshRequest())).ratings == 0
        await _resolve(manager, event.feedback_id)
        refreshed = await evaluator.refresh(FeedbackRefreshRequest())
        assert (refreshed.ratings, refreshed.models) == (1, 1)

        result = evaluator(
            MetricRequest(model=_record(ModelKey(id="rated")), requirements=ModelRequirements())
        )
        assert result.metrics[0].metric == Metric.QUALITY
        assert result.metrics[0].value == 0.8
        assert result.metrics[0].source == EvidenceSource.MEASURED

    asyncio.run(scenario())


def test_versioned_task_ratings_stay_scoped_to_that_version_and_task():
    async def scenario() -> None:
        manager = FeedbackManager()
        evaluator = FeedbackQualityEvaluator(FeedbackQualityConfig(manager=manager))
        key = ModelKey(id="rated", version="2")
        for score in (0.4, 0.8):
            event = await evaluator.submit(
                ModelQualityFeedbackRequest(key=key, score=score, task="summary")
            )
            await _resolve(manager, event.feedback_id)
        refreshed = await evaluator.refresh(FeedbackRefreshRequest())
        assert (refreshed.ratings, refreshed.models) == (2, 1)
        [rating] = evaluator(
            MetricRequest(model=_record(key), requirements=ModelRequirements())
        ).metrics
        assert rating.value == pytest.approx(0.6)
        assert (rating.task, rating.reference) == ("summary", "feedback-manager:2")
        unversioned = MetricRequest(
            model=_record(ModelKey(id="rated")), requirements=ModelRequirements()
        )
        assert evaluator(unversioned).metrics == ()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("payload", "metadata"),
    [
        ({"score": 2}, {}),
        ({"score": True}, {}),
        ({"score": 0.5}, {"version": 3}),
        ({"score": 0.5}, {"task": ["summary"]}),
    ],
)
def test_invalid_stored_ratings_are_rejected_on_refresh(payload, metadata):
    async def scenario() -> None:
        manager = FeedbackManager()
        event = await manager.submit(
            SubmitFeedbackRequest(
                source="human",
                category=QUALITY_CATEGORY,
                target=FeedbackTarget(type=MODEL_TARGET_TYPE, id="rated", metadata=metadata),
                payload=payload,
            )
        )
        await _resolve(manager, event.feedback_id)
        evaluator = FeedbackQualityEvaluator(FeedbackQualityConfig(manager=manager))
        with pytest.raises(AGModelSelectError) as error:
            await evaluator.refresh(FeedbackRefreshRequest())
        assert error.value.info.code == ErrorCode.INVALID_OUTPUT

    asyncio.run(scenario())


def test_resourcera_admission_wraps_async_model_execution():
    async def scenario() -> None:
        runtime = ModelRuntime()
        key = ModelKey(id="bounded")
        register(runtime, key)
        async with ResourceManager(ResourceConfig(scope=Scope.PROCESS)) as manager:
            result = await execute_with_resources(
                ResourceExecutionRequest(
                    runtime=runtime,
                    manager=manager,
                    execution=ModelExecutionRequest(
                        key=key,
                        input=LanguageInput(prompt="admitted"),
                    ),
                    requirements=WorkloadRequirements(memory="1B"),
                )
            )
            assert result.admission.accepted
            assert isinstance(result.execution.output, LanguageOutput)
            assert result.execution.output.text == "admitted"

    asyncio.run(scenario())


def test_sufficiency_engine_assesses_task_readiness_offline():
    async def model_call(messages):
        return {
            "requirements": [
                {
                    "key": "use_case",
                    "description": "The task the model must perform",
                    "classification": "mandatory",
                    "status": "unresolved",
                    "necessity": "must_ask",
                    "reason": "Model selection depends on the task.",
                    "question": "What task should the model perform?",
                    "answer_type": "string",
                }
            ]
        }

    async def scenario() -> None:
        engine = SufficiencyEngine(EngineDependencies(model_call=model_call))
        result = await assess_task_readiness(
            TaskReadinessRequest(
                engine=engine,
                assessment=AssessmentRequest(task="Select a language model", preview_only=True),
            )
        )
        assert not result.sufficient
        assert result.blocking_requirements
        assert result.questions[0].required

    asyncio.run(scenario())


class _FailingAudit(XAIRuntime):
    def __init__(self, error: type[BaseException]) -> None:
        super().__init__()
        self.error = error
        self.finished: list[tuple[bool, bool]] = []

    async def record_evidence(self, evidence):
        raise self.error("audit-secret")

    async def finish_run(self, request):
        self.finished.append((request.cancelled, request.error is not None))
        await super().finish_run(request)


@pytest.mark.parametrize(
    ("error", "finished"),
    [(asyncio.CancelledError, (True, False)), (RuntimeError, (False, True))],
)
def test_agxai_run_is_closed_when_recording_is_interrupted(error, finished):
    async def scenario() -> None:
        runtime = ModelRuntime()
        register(runtime, ModelKey(id="only"), quality=0.5)
        audit_runtime = _FailingAudit(error)
        try:
            with pytest.raises(error):
                await record_selection(
                    AgxaiSelectionAuditRequest(
                        runtime=audit_runtime, selection=runtime.select(ModelSelectionRequest())
                    )
                )
            assert audit_runtime.finished == [finished]
        finally:
            await audit_runtime.close()

    asyncio.run(scenario())


def test_ecosystem_adapters_reject_unexpected_collaborators():
    runtime = ModelRuntime()
    execution = ModelExecutionRequest(key=ModelKey(id="m"), input=LanguageInput(prompt="p"))
    selection = runtime.select(ModelSelectionRequest())
    calls = (
        lambda: record_selection(AgxaiSelectionAuditRequest(runtime=object(), selection=selection)),
        lambda: assess_task_readiness(
            TaskReadinessRequest(engine=object(), assessment=AssessmentRequest(task="t"))
        ),
        lambda: execute_with_resources(
            ResourceExecutionRequest(
                runtime=object(),
                manager=object(),
                execution=execution,
                requirements=WorkloadRequirements(memory="1B"),
            )
        ),
        lambda: execute_with_resources(
            ResourceExecutionRequest(
                runtime=runtime,
                manager=object(),
                execution=execution,
                requirements=WorkloadRequirements(memory="1B"),
            )
        ),
    )
    for call in calls:
        with pytest.raises(AGModelSelectError) as error:
            asyncio.run(call())
        assert error.value.info.code == ErrorCode.INVALID_CONTRACT
    with pytest.raises(AGModelSelectError) as error:
        FeedbackQualityEvaluator(FeedbackQualityConfig(manager=object()))
    assert error.value.info.code == ErrorCode.INVALID_CONTRACT


def test_resourcera_rejection_is_busy_and_never_runs_the_model():
    class MustNotRun:
        def generate(self, request: LanguageInput) -> LanguageOutput:
            raise AssertionError("rejected admission must not execute the model")

    async def scenario() -> None:
        runtime = ModelRuntime()
        key = ModelKey(id="oversized")
        runtime.register(
            ModelRegistrationRequest(
                descriptor=ModelDescriptor(key=key, name="oversized", category=Category.LANGUAGE),
                model=MustNotRun(),
            )
        )
        async with ResourceManager(ResourceConfig(scope=Scope.PROCESS)) as manager:
            with pytest.raises(AGModelSelectError) as error:
                await execute_with_resources(
                    ResourceExecutionRequest(
                        runtime=runtime,
                        manager=manager,
                        execution=ModelExecutionRequest(key=key, input=LanguageInput(prompt="p")),
                        requirements=WorkloadRequirements(memory="1PB"),
                    )
                )
            assert error.value.info.code == ErrorCode.BUSY

    asyncio.run(scenario())
