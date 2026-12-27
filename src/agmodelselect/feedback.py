"""The boundary to Feedback Manager: record decisions and outcomes, load outcome history.

Only Feedback Manager's public API is used. A selection decision and an execution outcome are
separate records: recording a decision never implies that the selected model ran or succeeded.
`FEEDBACK_TYPES` registers both record types with Feedback Manager, which then validates each
payload, keeps a redaction policy from altering it, and treats an idempotency key reused for a
different record as a conflict.
"""

from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from itertools import batched
from types import MappingProxyType
from typing import Annotated, Any, Self
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from feedback_manager import (
    CloseFeedbackRequest,
    FeedbackCategory,
    FeedbackConflictError,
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
    FeedbackTypeSpec,
    GroupedFeedbackQuery,
    SubmitFeedbackRequest,
    SubmitFeedbackResult,
)
from pydantic import ConfigDict, Field, StrictBool, ValidationError, model_validator

from ._types import Contract, Identifier, Name, UtcDatetime
from .contracts import ModelSelectionResult, Strategy
from .errors import AGModelSelectError, ErrorCode, failure
from .history import (
    ExecutionOutcome,
    FeedbackHistory,
    OutcomeObservation,
    OutcomeReceipt,
    OutcomeReportRequest,
    _OutcomePayload,
)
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
# Feedback Manager reads at most this many targets per grouped query.
_GROUP_SIZE = 1_000
# Selection IDs derived from an idempotency key stay stable across retries.
_SELECTION_NAMESPACE = uuid5(NAMESPACE_URL, "https://github.com/smuniharish/agmodelselect")


class SelectionRecordRequest(Contract):
    """Record a selection decision so later outcomes can refer to it by ``selection_id``.

    With an ``idempotency_key`` and no explicit ``selection_id``, the ID is derived from the
    key, so a retry of the same decision returns the record stored the first time. Reusing
    the key for a different decision, another ``selection_id``, or an outcome report fails
    with ``conflict``.
    """

    result: ModelSelectionResult
    selection_id: UUID = Field(default_factory=uuid4)
    idempotency_key: Identifier | None = None

    @model_validator(mode="before")
    @classmethod
    def key_derived_selection_id(cls, data: Any) -> Any:
        """Derive ``selection_id`` from ``idempotency_key`` when only the key is given."""
        if isinstance(data, Mapping) and "selection_id" not in data:
            key = data.get("idempotency_key")
            if isinstance(key, str):
                return {**data, "selection_id": uuid5(_SELECTION_NAMESPACE, key)}
        return data


class SelectionRecord(Contract):
    """A stored selection decision; it says nothing about whether the model later ran.

    ``replayed`` is true when the ``idempotency_key`` was already stored and this record is the
    one stored the first time.
    """

    selection_id: UUID
    feedback_id: UUID
    selected: ModelKey | None
    recorded_at: UtcDatetime
    replayed: bool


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

    Feedback Manager filters out retracted, cancelled, and expired outcomes before
    ``limit_per_deployment`` applies, so they never displace older valid outcomes. The limit
    keeps each deployment's latest reports, in the order Feedback Manager stored them; the
    snapshot then lists observations by deployment and observation time. ``observed_after``
    skips outcomes observed before it in the store query, so old records do not use up the
    limit either.

    Deployments are read with grouped queries of up to 1,000 deployments each, in key order.
    ``max_observations`` bounds the whole snapshot: when the admissible outcomes would exceed
    it, loading fails with ``limit_exceeded`` instead of returning a partial history. Narrow
    ``keys``, lower ``limit_per_deployment``, or raise the budget (up to 1,000,000).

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


_OUTCOME_FIELDS = frozenset(_OutcomePayload.model_fields)
_SELECTION_FIELDS = frozenset(_StoredSelection.model_fields)

FEEDBACK_TYPES: Mapping[str, FeedbackTypeSpec] = MappingProxyType(
    {
        _OUTCOME_TYPE: FeedbackTypeSpec(
            categories=frozenset(_OUTCOME_CATEGORY.values()),
            target_types=frozenset({_DEPLOYMENT_TARGET}),
            payload_model=_OutcomePayload,
            fingerprint_fields=_OUTCOME_FIELDS,
            protected_fields=_OUTCOME_FIELDS,
        ),
        _SELECTION_TYPE: FeedbackTypeSpec(
            categories=frozenset({_SELECTION_CATEGORY}),
            target_types=frozenset({_SELECTION_TARGET}),
            payload_model=_StoredSelection,
            fingerprint_fields=_SELECTION_FIELDS,
            protected_fields=_SELECTION_FIELDS,
        ),
    }
)
"""The feedback types AGModelSelect stores; register them in every ``FeedbackManagerConfig``.

Feedback Manager then rejects malformed payloads, keeps a redaction policy from adding,
removing, or changing their fields, and treats an idempotency key reused with any different
field as a conflict.
"""


def _registers_feedback_types(manager: FeedbackManager) -> bool:
    registered = manager.config.feedback_types or {}
    return all(registered.get(name) == spec for name, spec in FEEDBACK_TYPES.items())


def _target_id(key: ModelKey, task: str | None) -> str:
    # Identifiers never contain "/", so the four parts cannot be confused.
    return "/".join((key.id, key.version or "", key.deployment or "", task or ""))


def _translated(error: FeedbackManagerError) -> AGModelSelectError:
    if isinstance(error, FeedbackStoreError):
        return failure(ErrorCode.FEEDBACK_UNAVAILABLE, "Feedback store is unavailable")
    if isinstance(error, FeedbackNotFoundError):
        return failure(ErrorCode.NOT_FOUND, "Feedback record not found")
    if isinstance(error, FeedbackConflictError):
        return failure(ErrorCode.CONFLICT, "Idempotency key belongs to a different record")
    if isinstance(error, FeedbackLifecycleError):
        return failure(ErrorCode.CONFLICT, "Feedback record cannot change from its current state")
    return failure(ErrorCode.FEEDBACK_REJECTED, "Feedback Manager rejected the operation")


def _observation(event: FeedbackEvent) -> OutcomeObservation | None:
    """Read a stored outcome, or return ``None`` if any part of the record disagrees."""
    if event.feedback_type != _OUTCOME_TYPE or event.target.type != _DEPLOYMENT_TARGET:
        return None
    # Fields a redaction policy added are not part of the outcome.
    fields = {name: value for name, value in event.payload.items() if name in _OUTCOME_FIELDS}
    fields |= {"feedback_id": event.feedback_id, "observed_at": event.observed_or_created_at}
    try:
        item = OutcomeObservation.model_validate(fields)
    except ValidationError:
        return None
    if event.category != _OUTCOME_CATEGORY[item.outcome]:
        return None
    return item if event.target.id == _target_id(item.key, item.task) else None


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


def _rejected_selection() -> AGModelSelectError:
    # Never echo the stored payload: a redaction policy may have masked secrets in it.
    return failure(ErrorCode.FEEDBACK_REJECTED, "Stored selection record is not valid")


class _FeedbackLedger:
    """Translate AGModelSelect requests into Feedback Manager's public contracts."""

    def __init__(self, manager: FeedbackManager) -> None:
        self._manager = manager

    async def _submit(self, request: SubmitFeedbackRequest) -> SubmitFeedbackResult:
        try:
            return await self._manager.submit(request)
        except FeedbackManagerError as error:
            raise _translated(error) from error

    async def record_selection(self, request: SelectionRecordRequest) -> SelectionRecord:
        decision = _decision(request.result)
        submitted = await self._submit(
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
        event = submitted.event
        # Feedback Manager enforces the record type; a custom store must still return it intact.
        try:
            stored = _StoredSelection.model_validate(event.payload)
        except ValidationError:
            raise _rejected_selection() from None
        if event.target.id != str(request.selection_id) or stored != decision:
            raise _rejected_selection()
        return SelectionRecord(
            selection_id=request.selection_id,
            feedback_id=event.feedback_id,
            selected=stored.selected,
            recorded_at=event.created_at,
            replayed=submitted.replayed,
        )

    async def report_outcome(self, request: OutcomeReportRequest) -> OutcomeReceipt:
        submitted = await self._submit(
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
        observation = _observation(submitted.event)
        if observation is None:
            raise failure(ErrorCode.FEEDBACK_REJECTED, "Stored feedback is not a valid outcome")
        return OutcomeReceipt(observation=observation, replayed=submitted.replayed)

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
        query = FeedbackQuery(
            feedback_type=_OUTCOME_TYPE,
            target_type=_DEPLOYMENT_TARGET,
            statuses=_ADMISSIBLE,
            observed_after=request.observed_after,
            newest_first=True,
        )
        observations: list[OutcomeObservation] = []
        invalid = 0
        try:
            for chunk in batched(keys, _GROUP_SIZE):
                targets = [_target_id(key, request.task) for key in chunk]
                groups = await self._manager.query_grouped(
                    GroupedFeedbackQuery(
                        target_ids=frozenset(targets),
                        query=query,
                        limit_per_target=request.limit_per_deployment,
                    )
                )
                for target in targets:
                    for event in groups[target]:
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
