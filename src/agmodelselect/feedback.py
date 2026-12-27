"""The boundary to Feedback Manager: record decisions and outcomes, load outcome history.

Only Feedback Manager's public API is used. A selection decision and an execution outcome are
separate records: recording a decision never implies that the selected model ran or succeeded.
`FEEDBACK_TYPES` registers both record types with Feedback Manager, which then validates each
payload, keeps a redaction policy from altering it, and treats an idempotency key reused for a
different record as a conflict.

The manager is either a ``FeedbackManager``, which reads and writes only records without a
tenant, or a ``TenantFeedbackManager`` from ``FeedbackManager.for_tenant``, which reads and
writes only its tenant's records. Every record read back is checked against that scope too.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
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
from feedback_manager.api.scoped import TenantFeedbackManager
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
    """Load each deployment's most recently reported valid outcomes for ``task``.

    For every deployment, the snapshot holds its ``limit_per_deployment`` most recently
    reported outcomes that are admissible and valid, or all of them when there are fewer.
    Feedback Manager filters out retracted, cancelled, and expired outcomes before its limit
    applies; AGModelSelect then checks every record's type, category, target, source, payload,
    and timestamps. A record that fails any check is counted in ``invalid_records`` and never
    displaces an older valid outcome: when invalid records fill a deployment's first read,
    its next read doubles the per-deployment limit until enough valid outcomes are found or
    its history is exhausted. ``observed_after`` skips outcomes observed before it in the store
    query, so old records use up no limit either.

    ``max_records`` bounds every record read from Feedback Manager, including invalid records
    and records read again by a larger read; queries are sized so they can never return more
    than the budget left. When a complete snapshot would need more, loading fails with
    ``limit_exceeded`` instead of returning a partial history, skipping deployments, or
    lowering the limit. Narrow ``keys``, lower ``limit_per_deployment``, or raise the budget
    (up to 1,000,000). Deployments are read in key order, in grouped queries of up to 1,000
    deployments that never ask for more than the budget left.

    ``keys`` selects deployments; when empty, every registered deployment is used. Outcomes
    for another task are never loaded.
    """

    task: Identifier | None = None
    keys: Annotated[frozenset[ModelKey], Field(max_length=10_000)] = frozenset()
    limit_per_deployment: Annotated[int, Field(strict=True, ge=1, le=10_000)] = 1_000
    max_records: Annotated[int, Field(strict=True, ge=1, le=1_000_000)] = 100_000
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

type _Manager = FeedbackManager | TenantFeedbackManager


def _registers_feedback_types(manager: _Manager) -> bool:
    # A tenant facade shares its manager's configuration, so validate the manager it wraps.
    root = manager.manager if isinstance(manager, TenantFeedbackManager) else manager
    registered = root.config.feedback_types or {}
    return all(registered.get(name) == spec for name, spec in FEEDBACK_TYPES.items())


def _target_id(key: ModelKey, task: str | None) -> str:
    # Identifiers never contain "/", so the four parts cannot be confused.
    return "/".join((key.id, key.version or "", key.deployment or "", task or ""))


def _tenant(event: FeedbackEvent) -> str | None:
    context = event.execution_context
    return None if context is None else context.tenant_id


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


def _nonconforming_store() -> AGModelSelectError:
    return failure(ErrorCode.FEEDBACK_UNAVAILABLE, "Feedback store returned records out of scope")


def _over_budget() -> AGModelSelectError:
    return failure(
        ErrorCode.LIMIT_EXCEEDED,
        "History exceeds max_records; narrow keys, lower limit_per_deployment, "
        "or raise max_records",
    )


def _observation(event: FeedbackEvent, target_id: str) -> OutcomeObservation | None:
    """Read a stored outcome for ``target_id``, or ``None`` if any part of the record disagrees."""
    if (
        event.feedback_type != _OUTCOME_TYPE
        or event.target.type != _DEPLOYMENT_TARGET
        or event.target.id != target_id
    ):
        return None
    # Fields a redaction policy added are not part of the outcome.
    fields = {name: value for name, value in event.payload.items() if name in _OUTCOME_FIELDS}
    fields |= {"feedback_id": event.feedback_id, "observed_at": event.observed_or_created_at}
    try:
        item = OutcomeObservation.model_validate(fields)
    except ValidationError:
        return None
    if event.category != _OUTCOME_CATEGORY[item.outcome] or event.source != item.source:
        return None
    return item if _target_id(item.key, item.task) == target_id else None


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


def _envelope_matches(
    submitted: SubmitFeedbackRequest, stored: SubmitFeedbackResult, tenant: str | None
) -> bool:
    """Whether the stored event is the record submitted, apart from its payload."""
    event = stored.event
    return (
        event.feedback_type == submitted.feedback_type
        and event.category == submitted.category
        and event.target == submitted.target
        and event.source == submitted.source
        and event.idempotency_key == submitted.idempotency_key
        and _tenant(event) == tenant
        # A replay may carry a regenerated observation time; the first submission may not.
        and (stored.replayed or event.observed_at == submitted.observed_at)
    )


def _rejected_selection() -> AGModelSelectError:
    # Never echo the stored payload: a redaction policy may have masked secrets in it.
    return failure(ErrorCode.FEEDBACK_REJECTED, "Stored selection record is not valid")


def _rejected_outcome() -> AGModelSelectError:
    return failure(ErrorCode.FEEDBACK_REJECTED, "Stored feedback is not a valid outcome")


@dataclass(slots=True)
class _Read:
    """One deployment's latest read: its valid outcomes, newest first, and invalid records."""

    observations: list[OutcomeObservation]
    invalid: int


def _read(events: Sequence[FeedbackEvent], target: str, limit: int) -> _Read:
    # Only the records up to the limit-th valid one are part of the snapshot.
    read = _Read([], 0)
    for event in events:
        if len(read.observations) == limit:
            break
        item = _observation(event, target) if event.status in _ADMISSIBLE else None
        if item is None:
            read.invalid += 1
        else:
            read.observations.append(item)
    return read


class _FeedbackLedger:
    """Translate AGModelSelect requests into Feedback Manager's public contracts."""

    def __init__(self, manager: _Manager) -> None:
        self._manager = manager
        self._tenant = manager.tenant_id if isinstance(manager, TenantFeedbackManager) else None

    async def _submit(self, request: SubmitFeedbackRequest) -> SubmitFeedbackResult:
        try:
            return await self._manager.submit(request)
        except FeedbackManagerError as error:
            raise _translated(error) from error

    async def record_selection(self, request: SelectionRecordRequest) -> SelectionRecord:
        decision = _decision(request.result)
        submission = SubmitFeedbackRequest(
            source=FeedbackSource.SYSTEM,
            category=_SELECTION_CATEGORY,
            feedback_type=_SELECTION_TYPE,
            target=FeedbackTarget(type=_SELECTION_TARGET, id=str(request.selection_id)),
            observed_at=request.result.evaluated_at,
            payload=decision.model_dump(mode="json"),
            idempotency_key=request.idempotency_key,
        )
        submitted = await self._submit(submission)
        # Feedback Manager enforces the record type; a custom store must still return it intact.
        if not _envelope_matches(submission, submitted, self._tenant):
            raise _rejected_selection()
        event = submitted.event
        try:
            stored = _StoredSelection.model_validate(event.payload)
        except ValidationError:
            raise _rejected_selection() from None
        if stored != decision:
            raise _rejected_selection()
        return SelectionRecord(
            selection_id=request.selection_id,
            feedback_id=event.feedback_id,
            selected=stored.selected,
            recorded_at=event.created_at,
            replayed=submitted.replayed,
        )

    async def report_outcome(self, request: OutcomeReportRequest) -> OutcomeReceipt:
        target = _target_id(request.key, request.task)
        payload = request.model_dump(mode="json", exclude={"idempotency_key", "observed_at"})
        submission = SubmitFeedbackRequest(
            source=FeedbackSource(request.source),
            category=_OUTCOME_CATEGORY[request.outcome],
            feedback_type=_OUTCOME_TYPE,
            target=FeedbackTarget(type=_DEPLOYMENT_TARGET, id=target),
            observed_at=request.observed_at,
            payload=payload,
            idempotency_key=request.idempotency_key,
        )
        submitted = await self._submit(submission)
        event = submitted.event
        stored = {name: value for name, value in event.payload.items() if name in _OUTCOME_FIELDS}
        observation = _observation(event, target)
        if (
            observation is None
            or stored != payload
            or not _envelope_matches(submission, submitted, self._tenant)
        ):
            raise _rejected_outcome()
        return OutcomeReceipt(observation=observation, replayed=submitted.replayed)

    async def retract_outcome(self, request: OutcomeRetractionRequest) -> OutcomeRetraction:
        try:
            event = await self._manager.get(FeedbackIdRequest(feedback_id=request.feedback_id))
            # An unscoped manager sees every tenant's records; it may only retract unscoped ones.
            if (
                event is None
                or event.feedback_type != _OUTCOME_TYPE
                or _tenant(event) != self._tenant
            ):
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
            tenant_id=self._tenant,
            unscoped_only=self._tenant is None,
        )
        try:
            reads = await self._read_all(
                [_target_id(key, request.task) for key in keys], query, request
            )
        except FeedbackManagerError as error:
            raise _translated(error) from error
        observations = [item for read in reads.values() for item in read.observations]
        observations.sort(
            key=lambda item: (_key_order(item.key), item.observed_at, item.feedback_id)
        )
        return FeedbackHistory(
            task=request.task,
            retrieved_at=datetime.now(UTC),
            observations=tuple(observations),
            invalid_records=sum(read.invalid for read in reads.values()),
        )

    async def _read_all(
        self, targets: list[str], query: FeedbackQuery, request: FeedbackHistoryRequest
    ) -> dict[str, _Read]:
        # Feedback Manager has no cursor, so a deployment whose read held too few valid outcomes
        # is read again with twice the limit. Every record returned counts against the budget.
        # A query never asks for more than the budget left plus one record, which tells a
        # history that fits exactly from one that does not.
        limit = request.limit_per_deployment
        remaining = request.max_records
        reads: dict[str, _Read] = {}
        pending, window = targets, limit
        while pending:
            unfinished: list[str] = []
            position = 0
            while position < len(pending):
                size = min(_GROUP_SIZE, remaining // window, len(pending) - position)
                # When not even one deployment fits, read one with only the budget left.
                cap = window if size else remaining + 1
                chunk = pending[position : position + max(size, 1)]
                position += len(chunk)
                groups = await self._manager.query_grouped(
                    GroupedFeedbackQuery(
                        target_ids=frozenset(chunk), query=query, limit_per_target=cap
                    )
                )
                for target in chunk:
                    events = groups[target]
                    if len(events) > cap or any(_tenant(event) != self._tenant for event in events):
                        raise _nonconforming_store()
                    remaining -= len(events)
                    if remaining < 0:
                        raise _over_budget()
                    reads[target] = read = _read(events, target, limit)
                    if len(read.observations) < limit and len(events) == cap:
                        unfinished.append(target)
            pending, window = unfinished, window * 2
        return reads
