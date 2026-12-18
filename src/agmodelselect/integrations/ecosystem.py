"""Adapters for the AGXAI model-selection ecosystem."""

import asyncio
import math
from collections import defaultdict
from threading import RLock
from uuid import UUID

from agxai import (
    Audience,
    DecisionInput,
    EvidenceInput,
    EvidenceType,
    Explanation,
    ExplanationRequest,
    FinishRunRequest,
    StartRunRequest,
    XAIRuntime,
)
from feedback_manager import (
    FeedbackEvent,
    FeedbackManager,
    FeedbackQuery,
    FeedbackStatus,
    FeedbackTarget,
    SubmitFeedbackRequest,
)
from pydantic import Field
from resourcera import (
    AdmissionDecision,
    AdmissionRejectedError,
    AdmissionRequest,
    ResourceManager,
    WorkloadRequirements,
)
from sufficiency_engine import AssessmentRequest, AssessmentResult, SufficiencyEngine

from ..contracts import (
    Contract,
    EvaluationMetric,
    EvidenceSource,
    Identifier,
    Metric,
    ModelKey,
    ModelSelectionResult,
    UnitInterval,
)
from ..errors import ErrorCode, failure
from ..evaluation import MetricRequest, MetricResult
from ..operations import ModelExecutionRequest, ModelExecutionResult
from ..runtime import ModelRuntime

QUALITY_CATEGORY = "agmodelselect_quality"
QUALITY_FEEDBACK_TYPE = "model_quality"
MODEL_TARGET_TYPE = "model"


class AgxaiSelectionAuditRequest(Contract):
    """Record a completed selection result in an application-owned AGXAI runtime."""

    runtime: object = Field(exclude=True, repr=False)
    selection: ModelSelectionResult


class AgxaiSelectionAudit(Contract):
    """AGXAI identifiers for the recorded selection and candidate evidence."""

    run_id: UUID
    decision_id: UUID
    evidence_ids: tuple[UUID, ...]
    explanation: Explanation


def _action(key: ModelKey) -> str:
    return f"{key.id}:{key.version}" if key.version else key.id


def _feedback_metadata_string(event: FeedbackEvent, key: str) -> str | None:
    value = event.target.metadata.get(key)
    if value is not None and not isinstance(value, str):
        raise failure(ErrorCode.INVALID_OUTPUT, "Stored model rating metadata is invalid")
    return value


async def record_selection(request: AgxaiSelectionAuditRequest) -> AgxaiSelectionAudit:
    """Record candidate evidence and the selection decision without model inputs or outputs."""
    if not isinstance(request.runtime, XAIRuntime):
        raise failure(ErrorCode.INVALID_CONTRACT, "Expected an AGXAI XAIRuntime")

    selection = request.selection
    scored = (selection.selected, *selection.alternatives)
    evaluations = (
        tuple(score.evaluation for score in scored if score is not None) + selection.rejected
    )
    run = await request.runtime.start_run(StartRunRequest())
    try:
        with request.runtime.activate_run(run):
            evidence_ids: list[UUID] = []
            for evaluation in evaluations:
                descriptor = evaluation.model.descriptor
                key = descriptor.key
                metrics = [
                    {
                        "metric": item.metric.value,
                        "value": item.value,
                        "source": item.source.value,
                        "task": item.task,
                    }
                    for item in evaluation.evidence.metrics
                ]
                evidence = await request.runtime.record_evidence(
                    EvidenceInput(
                        evidence_type=EvidenceType.CUSTOM,
                        summary=(
                            f"Candidate {_action(key)} was "
                            f"{'eligible' if evaluation.eligible else 'ineligible'}."
                        ),
                        metadata={
                            "model_id": key.id,
                            "model_version": key.version,
                            "category": descriptor.category.value,
                            "metrics": metrics,
                            "unknown_metrics": sorted(
                                metric.value for metric in evaluation.evidence.unknown_metrics
                            ),
                            "rejections": [
                                {"code": reason.code.value, "field": reason.field}
                                for reason in evaluation.rejections
                            ],
                        },
                    )
                )
                evidence_ids.append(evidence.id)

            selected = (
                _action(selection.selected.evaluation.model.descriptor.key)
                if selection.selected is not None
                else "no_selection"
            )
            candidates = [
                _action(score.evaluation.model.descriptor.key)
                for score in scored
                if score is not None
            ]
            candidates.extend(_action(result.model.descriptor.key) for result in selection.rejected)
            candidates.append(selected)
            decision = await request.runtime.record_decision(
                DecisionInput(
                    selected_action=selected,
                    decision_type="model_selection",
                    candidate_actions=tuple(dict.fromkeys(candidates)),
                    evidence_ids=evidence_ids,
                    metadata={"strategy": selection.strategy.value},
                )
            )
            explanation = await request.runtime.explain_decision(
                ExplanationRequest(decision_id=decision.id, audience=Audience.DEVELOPER)
            )
    except asyncio.CancelledError:
        await request.runtime.finish_run(FinishRunRequest(run=run, cancelled=True))
        raise
    except BaseException:
        await request.runtime.finish_run(
            FinishRunRequest(run=run, error=RuntimeError("Selection audit recording failed"))
        )
        raise
    await request.runtime.finish_run(FinishRunRequest(run=run))
    return AgxaiSelectionAudit(
        run_id=run.execution.context.run_id,
        decision_id=decision.id,
        evidence_ids=tuple(evidence_ids),
        explanation=explanation,
    )


class ModelQualityFeedbackRequest(Contract):
    """Submit one normalized model-quality rating to feedback-manager."""

    key: ModelKey
    score: UnitInterval
    task: Identifier | None = None
    source: Identifier = "human"
    idempotency_key: Identifier | None = None


class FeedbackQualityConfig(Contract):
    """Feedback-manager instance and bounded query size for quality evidence."""

    manager: object = Field(exclude=True, repr=False)
    max_events: int = Field(default=10_000, ge=1, le=100_000)


class FeedbackRefreshRequest(Contract):
    """Bound the number of resolved quality ratings loaded into the evaluator."""

    limit: int = Field(default=10_000, ge=1, le=100_000)


class FeedbackRefreshResult(Contract):
    """Counts for the feedback snapshot loaded by the evaluator."""

    ratings: int = Field(ge=0)
    models: int = Field(ge=0)


class FeedbackQualityEvaluator:
    """Use resolved feedback ratings as measured quality evidence after refresh."""

    def __init__(self, config: FeedbackQualityConfig) -> None:
        if not isinstance(config.manager, FeedbackManager):
            raise failure(ErrorCode.INVALID_CONTRACT, "Expected a feedback-manager instance")
        self._manager = config.manager
        self._max_events = config.max_events
        self._lock = RLock()
        self._scores: dict[tuple[str, str | None, str | None], tuple[float, int]] = {}

    async def submit(self, request: ModelQualityFeedbackRequest) -> FeedbackEvent:
        """Store a model rating; ratings affect selection only after refresh."""
        target_metadata: dict[str, str] = {}
        if request.key.version is not None:
            target_metadata["version"] = request.key.version
        if request.task is not None:
            target_metadata["task"] = request.task
        return await self._manager.submit(
            SubmitFeedbackRequest(
                source=request.source,
                category=QUALITY_CATEGORY,
                feedback_type=QUALITY_FEEDBACK_TYPE,
                target=FeedbackTarget(
                    type=MODEL_TARGET_TYPE,
                    id=request.key.id,
                    metadata=target_metadata,
                ),
                payload={"score": request.score},
                idempotency_key=request.idempotency_key,
            )
        )

    async def refresh(self, request: FeedbackRefreshRequest) -> FeedbackRefreshResult:
        """Load resolved quality ratings into a thread-safe in-memory metric snapshot."""
        limit = min(request.limit, self._max_events)
        events = await self._manager.query(
            FeedbackQuery(
                category=QUALITY_CATEGORY,
                target_type=MODEL_TARGET_TYPE,
                status=FeedbackStatus.RESOLVED,
                newest_first=True,
                limit=limit,
            )
        )
        grouped: dict[tuple[str, str | None, str | None], list[float]] = defaultdict(list)
        for event in events:
            score = event.payload.get("score")
            if (
                not isinstance(score, (int, float))
                or isinstance(score, bool)
                or not math.isfinite(score)
                or not 0 <= score <= 1
            ):
                raise failure(ErrorCode.INVALID_OUTPUT, "Stored model rating is not a valid score")
            grouped[
                (
                    event.target.id,
                    _feedback_metadata_string(event, "version"),
                    _feedback_metadata_string(event, "task"),
                )
            ].append(float(score))
        snapshot = {
            key: (sum(scores) / len(scores), len(scores)) for key, scores in grouped.items()
        }
        with self._lock:
            self._scores = snapshot
        return FeedbackRefreshResult(
            ratings=sum(count for _, count in snapshot.values()),
            models=len({(key[0], key[1]) for key in snapshot}),
        )

    def __call__(self, request: MetricRequest) -> MetricResult:
        """Return global and task-scoped measured quality ratings for one model."""
        key = request.model.descriptor.key
        with self._lock:
            scores = tuple(
                (task, value, count)
                for (model_id, version, task), (value, count) in self._scores.items()
                if model_id == key.id and version == key.version
            )
        metrics = tuple(
            EvaluationMetric(
                metric=Metric.QUALITY,
                value=value,
                source=EvidenceSource.MEASURED,
                task=task,
                reference=f"feedback-manager:{count}",
            )
            for task, value, count in scores
        )
        return MetricResult(metrics=metrics)


class TaskReadinessRequest(Contract):
    """Assess whether a task has enough information before selecting a model."""

    engine: object = Field(exclude=True, repr=False)
    assessment: AssessmentRequest


async def assess_task_readiness(request: TaskReadinessRequest) -> AssessmentResult:
    """Run the configured Sufficiency Engine assessment; does not select or execute."""
    if not isinstance(request.engine, SufficiencyEngine):
        raise failure(ErrorCode.INVALID_CONTRACT, "Expected a SufficiencyEngine instance")
    return await request.engine.execute(request.assessment)


class ResourceExecutionRequest(Contract):
    """Execute one model request only after Resourcera admits its resource workload."""

    runtime: object = Field(exclude=True, repr=False)
    manager: object = Field(exclude=True, repr=False)
    execution: ModelExecutionRequest
    requirements: WorkloadRequirements


class ResourceExecutionResult(Contract):
    """Model execution result and the Resourcera admission decision."""

    execution: ModelExecutionResult
    admission: AdmissionDecision


async def execute_with_resources(request: ResourceExecutionRequest) -> ResourceExecutionResult:
    """Acquire a Resourcera admission lease before executing the model."""
    if not isinstance(request.runtime, ModelRuntime):
        raise failure(ErrorCode.INVALID_CONTRACT, "Expected a ModelRuntime instance")
    if not isinstance(request.manager, ResourceManager):
        raise failure(ErrorCode.INVALID_CONTRACT, "Expected a Resourcera ResourceManager")
    try:
        async with request.manager.admission(
            AdmissionRequest(requirements=request.requirements)
        ) as admission:
            result = await request.runtime.aexecute(request.execution)
    except AdmissionRejectedError:
        raise failure(ErrorCode.BUSY, "Resource admission rejected model execution") from None
    return ResourceExecutionResult(execution=result, admission=admission)


__all__ = [
    "AgxaiSelectionAudit",
    "AgxaiSelectionAuditRequest",
    "FeedbackQualityConfig",
    "FeedbackQualityEvaluator",
    "FeedbackRefreshRequest",
    "FeedbackRefreshResult",
    "ModelQualityFeedbackRequest",
    "ResourceExecutionRequest",
    "ResourceExecutionResult",
    "TaskReadinessRequest",
    "assess_task_readiness",
    "execute_with_resources",
    "record_selection",
]
