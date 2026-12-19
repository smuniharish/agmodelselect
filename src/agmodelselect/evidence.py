"""Serializable evidence supplied by the application, never by model invocation."""

from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, model_validator

from ._types import (
    Contract,
    Currency,
    Identifier,
    Metadata,
    NonNegative,
    TokenCount,
    UnitInterval,
)

Money = Annotated[Decimal, Field(ge=0, max_digits=30, decimal_places=12)]


class EvidenceSource(StrEnum):
    """Origin of a value, distinct from its named source or collection time."""

    DECLARED = "declared"
    ESTIMATED = "estimated"
    MEASURED = "measured"
    UNKNOWN = "unknown"


class PerformanceMetric(StrEnum):
    """Performance measures with explicit units and aggregation semantics."""

    MEAN_LATENCY_MS = "mean_latency_ms"
    P50_LATENCY_MS = "p50_latency_ms"
    P95_LATENCY_MS = "p95_latency_ms"
    TIME_TO_FIRST_TOKEN_MS = "time_to_first_token_ms"  # noqa: S105 -- metric unit
    TOKENS_PER_SECOND = "tokens_per_second"
    REQUESTS_PER_SECOND = "requests_per_second"
    CONCURRENCY_LIMIT = "concurrency_limit"


class AvailabilityStatus(StrEnum):
    """Externally assessed availability, not registration status."""

    UNKNOWN = "unknown"
    AVAILABLE = "available"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"


class _Observation(Contract):
    observed_at: AwareDatetime
    reference: Identifier
    metadata: Metadata = Field(default_factory=dict, repr=False)


class PerformanceEvidence(_Observation):
    """One external aggregate, estimate, or declaration for a performance metric."""

    kind: Literal["performance"] = "performance"
    metric: PerformanceMetric
    value: NonNegative | None = None
    source: EvidenceSource
    task: Identifier | None = None
    sample_size: Annotated[int, Field(strict=True, gt=0)] | None = None

    @model_validator(mode="after")
    def valid_measurement(self) -> Self:
        """Validate unknown values and integer concurrency limits."""
        if (self.value is None) != (self.source == EvidenceSource.UNKNOWN):
            raise ValueError("a metric value is required exactly when its source is known")
        if (
            self.metric == PerformanceMetric.CONCURRENCY_LIMIT
            and self.value is not None
            and not self.value.is_integer()
        ):
            raise ValueError("a concurrency limit must be a whole number")
        return self


class BenchmarkEvidence(_Observation):
    """Score on a named task benchmark with a declared higher-is-better scale."""

    kind: Literal["benchmark"] = "benchmark"
    benchmark: Identifier
    task: Identifier
    score: Annotated[float, Field(ge=-(10**12), le=10**12)]
    scale_min: Annotated[float, Field(ge=-(10**12), le=10**12)] = 0
    scale_max: Annotated[float, Field(ge=-(10**12), le=10**12)] = 1
    source: Literal[EvidenceSource.MEASURED, EvidenceSource.ESTIMATED, EvidenceSource.DECLARED]
    model_version: Identifier | None = None
    sample_size: Annotated[int, Field(strict=True, gt=0)] | None = None

    @model_validator(mode="after")
    def valid_scale(self) -> Self:
        """Require a nonempty scale containing the observed score."""
        if self.scale_min >= self.scale_max or not self.scale_min <= self.score <= self.scale_max:
            raise ValueError("benchmark score must lie on a nonempty scale")
        return self

    @property
    def normalized_score(self) -> float:
        """Linearly map the declared scale to zero through one."""
        return (self.score - self.scale_min) / (self.scale_max - self.scale_min)


class AvailabilityEvidence(_Observation):
    """Externally reported availability or health at a specific time."""

    kind: Literal["availability"] = "availability"
    status: AvailabilityStatus


class TelemetryEvidence(_Observation):
    """Raw application observations; not implicitly pooled into ranking metrics."""

    kind: Literal["telemetry"] = "telemetry"
    input_tokens: TokenCount | None = None
    output_tokens: TokenCount | None = None
    actual_cost: Money | None = None
    currency: Currency | None = None
    latency_ms: NonNegative | None = None
    time_to_first_token_ms: NonNegative | None = None

    @model_validator(mode="after")
    def valid_telemetry(self) -> Self:
        """Require at least one observation and a currency for actual cost."""
        if (self.actual_cost is None) != (self.currency is None):
            raise ValueError("actual cost and currency must be supplied together")
        if all(
            value is None
            for value in (
                self.input_tokens,
                self.output_tokens,
                self.actual_cost,
                self.latency_ms,
                self.time_to_first_token_ms,
            )
        ):
            raise ValueError("telemetry must contain at least one observation")
        return self


class FeedbackEvidence(_Observation):
    """External user feedback or evaluation outcome, not a benchmark score."""

    kind: Literal["feedback"] = "feedback"
    rating: UnitInterval | None = None
    outcome: Identifier | None = None

    @model_validator(mode="after")
    def valid_feedback(self) -> Self:
        """Require a rating or an outcome."""
        if self.rating is None and self.outcome is None:
            raise ValueError("feedback requires a rating or an outcome")
        return self


EvidenceRecord = Annotated[
    PerformanceEvidence
    | BenchmarkEvidence
    | AvailabilityEvidence
    | TelemetryEvidence
    | FeedbackEvidence,
    Field(discriminator="kind"),
]
