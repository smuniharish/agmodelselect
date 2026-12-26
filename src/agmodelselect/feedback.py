"""The boundary to Feedback Manager: record decisions and outcomes, load outcome history.

Only Feedback Manager's public API is used. A selection decision and an execution outcome are
separate records: recording a decision never implies that the selected model ran or succeeded.
"""

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID, uuid4

from feedback_manager import (
    CloseFeedbackRequest,
    FeedbackCategory,
    FeedbackEvent,
    FeedbackIdRequest,
    FeedbackLifecycleError,
    FeedbackManager,
    FeedbackManagerError,
    FeedbackNotFoundError,
    FeedbackQuery,
    FeedbackSource,
    FeedbackStatus,
    FeedbackStoreError,
    FeedbackTarget,
    FeedbackTargetType,
    SubmitFeedbackRequest,
)
from pydantic import Field, ValidationError

from ._types import Contract, Identifier, Name, UtcDatetime
from .contracts import ModelSelectionResult
from .errors import AGModelSelectError, ErrorCode, failure
from .history import ExecutionOutcome, FeedbackHistory, OutcomeObservation, OutcomeReportRequest
from .profile import ModelKey, _key_order

_DEPLOYMENT_TARGET = FeedbackTargetType("agmodelselect.deployment")
_SELECTION_TARGET = FeedbackTargetType("agmodelselect.selection")
_OUTCOME_TYPE = "agmodelselect.outcome"
_SELECTION_TYPE = "agmodelselect.selection"
_SELECTION_CATEGORY = FeedbackCategory("model_selection")
# Retracted (rejected), withdrawn (cancelled), and expired records are not evidence.
_ADMISSIBLE = frozenset(
    {
        FeedbackStatus.RECEIVED,
        FeedbackStatus.ACKNOWLEDGED,
        FeedbackStatus.HANDLED,
        FeedbackStatus.RESOLVED,
    }
)


class SelectionRecordRequest(Contract):
    """Record a selection decision so later outcomes can refer to it by ``selection_id``."""

    result: ModelSelectionResult
    selection_id: UUID = Field(default_factory=uuid4)
    idempotency_key: Identifier | None = None


class SelectionRecord(Contract):
    """A stored selection decision; it says nothing about whether the model later ran."""

    selection_id: UUID
    feedback_id: UUID
    selected: ModelKey | None
    recorded_at: UtcDatetime


class OutcomeRetractionRequest(Contract):
    """Retract a reported outcome, for example one reported in error, so it is never used again.

    Report a corrected outcome separately. Outcomes already resolved in Feedback Manager are
    final and cannot be retracted.
    """

    feedback_id: UUID
    reason: Name | None = None


class OutcomeRetraction(Contract):
    """Confirmation that an outcome was retracted."""

    feedback_id: UUID
    retracted_at: UtcDatetime


class FeedbackHistoryRequest(Contract):
    """Load each deployment's most recently reported outcomes for ``task``.

    ``limit_per_deployment`` keeps the latest reports, in the order Feedback Manager stored
    them; the snapshot then lists observations by deployment and observation time.
    ``observed_after`` skips outcomes observed before it in the store query, so old records do
    not use up the limit.

    ``keys`` selects deployments; when empty, every registered deployment is used. Outcomes
    for another task, and retracted, cancelled, or expired outcomes, are never loaded.
    """

    task: Identifier | None = None
    keys: Annotated[frozenset[ModelKey], Field(max_length=10_000)] = frozenset()
    limit_per_deployment: Annotated[int, Field(strict=True, ge=1, le=10_000)] = 1_000
    observed_after: UtcDatetime | None = None


def _target_id(key: ModelKey, task: str | None) -> str:
    # Identifiers never contain "/", so the four parts cannot be confused.
    return "/".join((key.id, key.version or "", key.deployment or "", task or ""))


def _translated(error: FeedbackManagerError) -> AGModelSelectError:
    if isinstance(error, FeedbackStoreError):
        return failure(ErrorCode.FEEDBACK_UNAVAILABLE, "Feedback store is unavailable")
    if isinstance(error, FeedbackNotFoundError):
        return failure(ErrorCode.NOT_FOUND, "Feedback record not found")
    if isinstance(error, FeedbackLifecycleError):
        return failure(ErrorCode.CONFLICT, "Feedback record cannot change from its current state")
    return failure(ErrorCode.FEEDBACK_REJECTED, "Feedback Manager rejected the operation")


def _observation(event: FeedbackEvent) -> OutcomeObservation | None:
    try:
        item = OutcomeObservation.model_validate(
            {
                **event.payload,
                "feedback_id": event.feedback_id,
                "observed_at": event.observed_or_created_at,
            }
        )
    except ValidationError:
        return None
    return item if event.target.id == _target_id(item.key, item.task) else None


def _replayed(event: FeedbackEvent, feedback_type: str) -> FeedbackEvent:
    if event.feedback_type != feedback_type:
        raise failure(ErrorCode.CONFLICT, "Idempotency key belongs to another feedback record")
    return event


class _FeedbackLedger:
    """Translate AGModelSelect requests into Feedback Manager's public contracts."""

    def __init__(self, manager: FeedbackManager) -> None:
        self._manager = manager

    async def _submit(self, request: SubmitFeedbackRequest) -> FeedbackEvent:
        try:
            return await self._manager.submit(request)
        except FeedbackManagerError as error:
            raise _translated(error) from error

    async def record_selection(self, request: SelectionRecordRequest) -> SelectionRecord:
        result = request.result
        selected = result.selected.key if result.selected is not None else None
        ranked = (
            *((result.selected,) if result.selected is not None else ()),
            *result.alternatives,
        )
        event = _replayed(
            await self._submit(
                SubmitFeedbackRequest(
                    source=FeedbackSource.SYSTEM,
                    category=_SELECTION_CATEGORY,
                    feedback_type=_SELECTION_TYPE,
                    target=FeedbackTarget(type=_SELECTION_TARGET, id=str(request.selection_id)),
                    observed_at=result.evaluated_at,
                    payload={
                        "task": result.task,
                        "strategy": result.strategy.value,
                        "selected": selected.model_dump(mode="json") if selected else None,
                        "ranked": [item.key.model_dump(mode="json") for item in ranked],
                        "rejected": [item.key.model_dump(mode="json") for item in result.rejected],
                        "feedback_influenced": result.feedback_influenced,
                    },
                    idempotency_key=request.idempotency_key,
                )
            ),
            _SELECTION_TYPE,
        )
        stored = event.payload["selected"]
        return SelectionRecord(
            selection_id=UUID(event.target.id),
            feedback_id=event.feedback_id,
            selected=ModelKey.model_validate(stored) if stored is not None else None,
            recorded_at=event.created_at,
        )

    async def report_outcome(self, request: OutcomeReportRequest) -> OutcomeObservation:
        event = _replayed(
            await self._submit(
                SubmitFeedbackRequest(
                    source=FeedbackSource(request.source),
                    category=(
                        FeedbackCategory.COMPLETION
                        if request.outcome == ExecutionOutcome.SUCCESS
                        else FeedbackCategory.FAILURE
                    ),
                    feedback_type=_OUTCOME_TYPE,
                    target=FeedbackTarget(
                        type=_DEPLOYMENT_TARGET, id=_target_id(request.key, request.task)
                    ),
                    observed_at=request.observed_at,
                    payload=request.model_dump(
                        mode="json", exclude={"idempotency_key", "observed_at"}
                    ),
                    idempotency_key=request.idempotency_key,
                )
            ),
            _OUTCOME_TYPE,
        )
        observation = _observation(event)
        if observation is None:
            raise failure(ErrorCode.FEEDBACK_REJECTED, "Stored feedback is not a valid outcome")
        return observation

    async def retract_outcome(self, request: OutcomeRetractionRequest) -> OutcomeRetraction:
        try:
            event = await self._manager.get(FeedbackIdRequest(feedback_id=request.feedback_id))
            if event is None or event.feedback_type != _OUTCOME_TYPE:
                raise failure(ErrorCode.NOT_FOUND, "Feedback record not found")
            closed = await self._manager.reject(
                CloseFeedbackRequest(feedback_id=request.feedback_id, reason=request.reason)
            )
        except FeedbackManagerError as error:
            raise _translated(error) from error
        return OutcomeRetraction(feedback_id=closed.feedback_id, retracted_at=closed.updated_at)

    async def load_history(
        self, request: FeedbackHistoryRequest, registered: Iterable[ModelKey]
    ) -> FeedbackHistory:
        keys = sorted(request.keys or registered, key=_key_order)
        observations: list[OutcomeObservation] = []
        invalid = 0
        try:
            for key in keys:
                events = await self._manager.query(
                    FeedbackQuery(
                        feedback_type=_OUTCOME_TYPE,
                        target_type=_DEPLOYMENT_TARGET,
                        target_id=_target_id(key, request.task),
                        observed_after=request.observed_after,
                        newest_first=True,
                        limit=request.limit_per_deployment,
                    )
                )
                for event in events:
                    if event.status not in _ADMISSIBLE:
                        continue
                    item = _observation(event)
                    if item is None:
                        invalid += 1
                    else:
                        observations.append(item)
        except FeedbackManagerError as error:
            raise _translated(error) from error
        observations.sort(
            key=lambda item: (_key_order(item.key), item.observed_at, item.feedback_id)
        )
        return FeedbackHistory(
            task=request.task,
            retrieved_at=datetime.now(UTC),
            observations=tuple(observations),
            invalid_records=invalid,
        )
