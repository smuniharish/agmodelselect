"""The boundary to Feedback Manager: record decisions and outcomes, load outcome history.

Only Feedback Manager's public API is used. A selection decision and an execution outcome are
separate records: recording a decision never implies that the selected model ran or succeeded.
"""

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Annotated, Self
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
from pydantic import ConfigDict, Field, StrictBool, ValidationError, model_validator

from ._types import Contract, Identifier, Name, UtcDatetime
from .contracts import ModelSelectionResult, Strategy
from .errors import AGModelSelectError, ErrorCode, failure
from .history import ExecutionOutcome, FeedbackHistory, OutcomeObservation, OutcomeReportRequest
from .profile import ModelKey, _key_order

_DEPLOYMENT_TARGET = FeedbackTargetType("agmodelselect.deployment")
_SELECTION_TARGET = FeedbackTargetType("agmodelselect.selection")
_OUTCOME_TYPE = "agmodelselect.outcome"
_SELECTION_TYPE = "agmodelselect.selection"
_SELECTION_CATEGORY = FeedbackCategory("model_selection")
_OUTCOME_CATEGORY = {
    ExecutionOutcome.SUCCESS: FeedbackCategory.COMPLETION,
    ExecutionOutcome.FAILURE: FeedbackCategory.FAILURE,
}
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
    """Record a selection decision so later outcomes can refer to it by ``selection_id``.

    Reusing an ``idempotency_key`` for the same decision returns the record stored with it,
    including its original ``selection_id`` when a new one was generated for the retry. Reusing
    it for a different decision, an explicitly different ``selection_id``, or an outcome
    report fails with ``conflict``. If the record Feedback Manager stored no longer describes
    the decision, for example after a redaction policy changed it, recording fails with
    ``feedback_rejected``.
    """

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
    """Load each deployment's most recently reported admissible outcomes for ``task``.

    Retracted, cancelled, and expired outcomes are skipped while reading, before
    ``limit_per_deployment`` applies, so they never displace older valid outcomes. The limit
    keeps each deployment's latest reports, in the order Feedback Manager stored them; the
    snapshot then lists observations by deployment and observation time. ``observed_after``
    skips outcomes observed before it in the store query, so old records do not use up the
    limit either.

    ``max_observations`` bounds the whole snapshot. Deployments are queried one at a time in
    key order; when their admissible outcomes would exceed the budget, loading fails with
    ``limit_exceeded`` instead of returning a partial history. Narrow ``keys``, lower
    ``limit_per_deployment``, or raise the budget (up to 1,000,000).

    ``keys`` selects deployments; when empty, every registered deployment is used. Outcomes
    for another task are never loaded.
    """

    task: Identifier | None = None
    keys: Annotated[frozenset[ModelKey], Field(max_length=10_000)] = frozenset()
    limit_per_deployment: Annotated[int, Field(strict=True, ge=1, le=10_000)] = 1_000
    max_observations: Annotated[int, Field(strict=True, ge=1, le=1_000_000)] = 100_000
    observed_after: UtcDatetime | None = None


class _StoredSelection(Contract):
    """The decision a selection record stores; checked again after Feedback Manager stores it."""

    model_config = ConfigDict(extra="ignore")

    task: Identifier | None
    strategy: Strategy
    selected: ModelKey | None
    ranked: tuple[ModelKey, ...]
    rejected: tuple[ModelKey, ...]
    feedback_influenced: StrictBool

    @model_validator(mode="after")
    def selected_ranks_first(self) -> Self:
        """The selected deployment, if any, is the first ranked one."""
        if self.selected != (self.ranked[0] if self.ranked else None):
            raise ValueError("the selected deployment must rank first")
        return self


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
    """Read a stored outcome, or return ``None`` if any part of the record disagrees."""
    if event.feedback_type != _OUTCOME_TYPE or event.target.type != _DEPLOYMENT_TARGET:
        return None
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
    if event.category != _OUTCOME_CATEGORY[item.outcome]:
        return None
    return item if event.target.id == _target_id(item.key, item.task) else None


def _conflict() -> AGModelSelectError:
    return failure(ErrorCode.CONFLICT, "Idempotency key belongs to another feedback record")


def _check_outcome_identity(event: FeedbackEvent, request: OutcomeReportRequest) -> None:
    # Feedback Manager returns the stored record when an idempotency key is reused; it must be
    # the same logical report. The observation time may legitimately differ on a retry.
    if (
        event.feedback_type != _OUTCOME_TYPE
        or event.target.type != _DEPLOYMENT_TARGET
        or event.target.id != _target_id(request.key, request.task)
        or event.category != _OUTCOME_CATEGORY[request.outcome]
        or event.source != FeedbackSource(request.source)
    ):
        raise _conflict()


def _stored_selection(event: FeedbackEvent, request: SelectionRecordRequest) -> _StoredSelection:
    if (
        event.feedback_type != _SELECTION_TYPE
        or event.target.type != _SELECTION_TARGET
        or event.category != _SELECTION_CATEGORY
    ):
        raise _conflict()
    replayed = event.target.id != str(request.selection_id)
    if replayed and "selection_id" in request.model_fields_set:
        raise _conflict()
    try:
        UUID(event.target.id)
        return _StoredSelection.model_validate(event.payload)
    except (ValidationError, ValueError):
        # Never echo the stored payload: a redaction policy may have masked secrets in it.
        raise failure(ErrorCode.FEEDBACK_REJECTED, "Stored selection record is not valid") from None


def _decision(result: ModelSelectionResult) -> _StoredSelection:
    ranked = (*((result.selected,) if result.selected is not None else ()), *result.alternatives)
    return _StoredSelection(
        task=result.task,
        strategy=result.strategy,
        selected=result.selected.key if result.selected is not None else None,
        ranked=tuple(item.key for item in ranked),
        rejected=tuple(item.key for item in result.rejected),
        feedback_influenced=result.feedback_influenced,
    )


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
        decision = _decision(request.result)
        event = await self._submit(
            SubmitFeedbackRequest(
                source=FeedbackSource.SYSTEM,
                category=_SELECTION_CATEGORY,
                feedback_type=_SELECTION_TYPE,
                target=FeedbackTarget(type=_SELECTION_TARGET, id=str(request.selection_id)),
                observed_at=request.result.evaluated_at,
                payload=decision.model_dump(mode="json"),
                idempotency_key=request.idempotency_key,
            )
        )
        stored = _stored_selection(event, request)
        if stored != decision:
            if event.target.id != str(request.selection_id):
                raise _conflict()
            raise failure(
                ErrorCode.FEEDBACK_REJECTED, "Stored selection record differs from the decision"
            )
        return SelectionRecord(
            selection_id=UUID(event.target.id),
            feedback_id=event.feedback_id,
            selected=stored.selected,
            recorded_at=event.created_at,
        )

    async def report_outcome(self, request: OutcomeReportRequest) -> OutcomeObservation:
        event = await self._submit(
            SubmitFeedbackRequest(
                source=FeedbackSource(request.source),
                category=_OUTCOME_CATEGORY[request.outcome],
                feedback_type=_OUTCOME_TYPE,
                target=FeedbackTarget(
                    type=_DEPLOYMENT_TARGET, id=_target_id(request.key, request.task)
                ),
                observed_at=request.observed_at,
                payload=request.model_dump(mode="json", exclude={"idempotency_key", "observed_at"}),
                idempotency_key=request.idempotency_key,
            )
        )
        _check_outcome_identity(event, request)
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

    async def _admissible(
        self, key: ModelKey, request: FeedbackHistoryRequest
    ) -> list[FeedbackEvent]:
        """Return the deployment's latest admissible records, newest first."""
        # A store query filters a single status and has no cursor, so the newest records are
        # read in a window that doubles until it holds enough admissible ones or every record:
        # retracted, cancelled, and expired records never take the place of older valid ones.
        limit = request.limit_per_deployment
        window = limit
        while True:
            events = await self._manager.query(
                FeedbackQuery(
                    feedback_type=_OUTCOME_TYPE,
                    target_type=_DEPLOYMENT_TARGET,
                    target_id=_target_id(key, request.task),
                    observed_after=request.observed_after,
                    newest_first=True,
                    limit=window,
                )
            )
            admissible = [event for event in events if event.status in _ADMISSIBLE]
            if len(admissible) >= limit or len(events) < window:
                return admissible[:limit]
            window *= 2

    async def load_history(
        self, request: FeedbackHistoryRequest, registered: Iterable[ModelKey]
    ) -> FeedbackHistory:
        keys = sorted(request.keys or registered, key=_key_order)
        observations: list[OutcomeObservation] = []
        invalid = 0
        try:
            for key in keys:
                for event in await self._admissible(key, request):
                    item = _observation(event)
                    if item is None:
                        invalid += 1
                        continue
                    if len(observations) == request.max_observations:
                        raise failure(
                            ErrorCode.LIMIT_EXCEEDED,
                            "History exceeds max_observations; narrow keys, lower "
                            "limit_per_deployment, or raise max_observations",
                        )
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
