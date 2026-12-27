"""Historical execution outcomes used to rank eligible deployments, never to admit them."""

from enum import StrEnum
from typing import Annotated, Self
from uuid import UUID

from pydantic import Field, model_validator

from ._types import Contract, Currency, Identifier, NonNegative, PositiveDuration, UtcDatetime
from .evidence import Money
from .profile import ModelKey

Confidence = Annotated[float, Field(gt=0, le=1, allow_inf_nan=False)]
"""How much an observation is trusted; zero-confidence observations are not recorded."""


class ExecutionOutcome(StrEnum):
    """What happened when the application executed the selected deployment."""

    SUCCESS = "success"
    FAILURE = "failure"


class _OutcomePayload(Contract):
    """The outcome fields Feedback Manager stores as the payload of an outcome record."""

    key: ModelKey
    task: Identifier | None = None
    outcome: ExecutionOutcome
    quality: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)] | None = None
    confidence: Confidence = 1
    source: Identifier = "application"
    selection_id: UUID | None = None
    latency_ms: NonNegative | None = None
    cost: Money | None = None
    currency: Currency | None = None

    @model_validator(mode="after")
    def consistent_outcome(self) -> Self:
        """A failure carries no quality, and cost requires a currency."""
        if self.outcome == ExecutionOutcome.FAILURE and self.quality is not None:
            raise ValueError("a failed execution has no quality score")
        if (self.cost is None) != (self.currency is None):
            raise ValueError("cost and currency must be supplied together")
        return self


class OutcomeReportRequest(_OutcomePayload):
    """Report how an execution of a selected deployment actually went.

    The application executes the model; AGModelSelect only records what it reports.
    ``quality`` grades a successful execution; a failure has no quality and counts as zero.
    ``latency_ms`` and ``cost`` are retained for provenance and downstream learning; ranking
    uses only the outcome and quality. ``selection_id`` links the outcome to a recorded
    selection. Reusing an ``idempotency_key`` with exactly the same report returns the outcome
    stored with it, even if ``observed_at`` was regenerated for the retry; reusing it with any
    other field changed, or for a selection record, fails with ``conflict``.
    """

    observed_at: UtcDatetime
    idempotency_key: Identifier | None = None


class OutcomeObservation(_OutcomePayload):
    """One reported execution outcome as stored by Feedback Manager under ``feedback_id``."""

    observed_at: UtcDatetime
    feedback_id: UUID

    @property
    def utility(self) -> float:
        """Return the quality of a success (1 when ungraded) or 0 for a failure."""
        if self.outcome == ExecutionOutcome.FAILURE:
            return 0.0
        return 1.0 if self.quality is None else self.quality


class OutcomeReceipt(Contract):
    """The stored outcome, and whether this report replayed an earlier one.

    ``replayed`` is true when the ``idempotency_key`` was already stored: nothing new was
    recorded, and ``observation`` is the outcome stored the first time.
    """

    observation: OutcomeObservation
    replayed: bool


class FeedbackHistory(Contract):
    """An immutable snapshot of outcomes for one task, loaded from Feedback Manager.

    Every observation belongs to ``task``; outcomes from other tasks never apply. A snapshot is
    never truncated: when the request's ``max_records`` budget would be exceeded, loading fails
    instead. ``invalid_records`` counts admissible stored records that could not be read as
    outcomes, such as a malformed payload or a category that contradicts the outcome; they
    are never used for ranking.
    """

    task: Identifier | None
    retrieved_at: UtcDatetime
    observations: Annotated[tuple[OutcomeObservation, ...], Field(max_length=1_000_000)]
    invalid_records: Annotated[int, Field(ge=0)] = 0

    @model_validator(mode="after")
    def single_task(self) -> Self:
        """Reject observations for another task and repeated feedback records."""
        if any(item.task != self.task for item in self.observations):
            raise ValueError("every observation must belong to the history's task")
        if len({item.feedback_id for item in self.observations}) != len(self.observations):
            raise ValueError("each feedback record may appear only once")
        return self


class HistoricalFeedback(Contract):
    """Rank eligible deployments by their recorded outcomes for the requested task.

    History never makes a deployment eligible or ineligible. An observation applies only to
    its exact deployment key, including the version. Observations older than ``max_age`` or
    later than ``evaluated_at`` plus the request's ``max_future_skew`` are excluded. A
    deployment's history is used once the summed confidence of its admissible observations
    reaches ``min_samples``; below that it is reported as insufficient and not scored.
    ``weight`` is relative to the strategy's ranking weights.
    """

    history: FeedbackHistory
    weight: Annotated[float, Field(gt=0, allow_inf_nan=False)] = 1
    min_samples: Annotated[float, Field(gt=0, le=1_000_000, allow_inf_nan=False)] = 3
    max_age: PositiveDuration | None = None


class HistoryStatus(StrEnum):
    """Whether a deployment's outcome history contributed to its score.

    ``USED`` history reached ``min_samples`` and contributed. ``INSUFFICIENT`` history is
    admissible but below ``min_samples``. ``NONE`` means no outcome was recorded, and
    ``EXCLUDED`` that every recorded outcome was older than ``max_age`` or future-dated. Only
    ``USED`` history affects a score; the others are unknown performance, never poor
    performance.
    """

    USED = "used"
    INSUFFICIENT = "insufficient"
    NONE = "none"
    EXCLUDED = "excluded"


class FeedbackSummary(Contract):
    """The outcome history behind one candidate's historical-feedback score.

    ``feedback_ids`` lists the admissible observations, oldest first, so every score can be
    traced back to Feedback Manager records. ``utility`` is their confidence-weighted mean.
    """

    status: HistoryStatus
    observations: Annotated[int, Field(ge=0)]
    effective_samples: NonNegative
    utility: Annotated[float, Field(ge=0, le=1)] | None
    newest_observed_at: UtcDatetime | None
    excluded_stale: Annotated[int, Field(ge=0)]
    excluded_future: Annotated[int, Field(ge=0)]
    feedback_ids: tuple[UUID, ...]
