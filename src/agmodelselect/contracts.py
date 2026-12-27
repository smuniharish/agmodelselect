"""Public discovery, eligibility, governance, and ranking contracts."""

from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Self

from pydantic import Field, model_validator

from ._types import (
    CapabilityId,
    Concurrency,
    Contract,
    Currency,
    Identifier,
    NonNegative,
    NonNegativeDuration,
    PositiveDuration,
    TokenCapacity,
    TokenCount,
    UnitInterval,
    UtcDatetime,
)
from .evidence import (
    AvailabilityEvidence,
    AvailabilityStatus,
    BenchmarkEvidence,
    EvidenceSource,
    Money,
    PerformanceEvidence,
)
from .history import FeedbackSummary, HistoricalFeedback
from .operations import ModelRecord
from .profile import (
    CapabilitySupport,
    GenerationSettings,
    Lifecycle,
    LLMProfile,
    Modalities,
    ModelKey,
    PricingUnit,
    ReasoningEffort,
)


class ModelFilter(Contract):
    """Registry filters; groups and providers match any requested value, tags match all."""

    groups: frozenset[Identifier] = frozenset()
    tags: frozenset[Identifier] = frozenset()
    providers: frozenset[Identifier] = frozenset()
    lifecycles: frozenset[Lifecycle] = frozenset()


class ModelListRequest(Contract):
    """Filtered, paginated listing, including disabled models by default."""

    filters: ModelFilter = Field(default_factory=ModelFilter)
    offset: Annotated[int, Field(ge=0)] = 0
    limit: Annotated[int, Field(ge=1, le=10_000)] = 100


class ModelListResult(Contract):
    """One page of registry records and the total matching count."""

    models: tuple[ModelRecord, ...]
    total: int


class TokenEstimate(Contract):
    """Estimated token counts plus reserved context headroom."""

    input_tokens: TokenCount
    output_tokens: TokenCount
    cached_input_tokens: TokenCount = 0
    reserved_system_tokens: TokenCount = 0
    safety_margin_tokens: TokenCount = 0

    @model_validator(mode="after")
    def cache_subset(self) -> Self:
        """Cached input tokens must be a subset of estimated input tokens."""
        if self.cached_input_tokens > self.input_tokens:
            raise ValueError("cached input tokens cannot exceed input tokens")
        return self

    @property
    def context_tokens(self) -> int:
        """Total occupancy, including reserve, output, and safety margin."""
        return (
            self.input_tokens
            + self.output_tokens
            + self.reserved_system_tokens
            + self.safety_margin_tokens
        )


class ParameterBounds(Contract):
    """Inclusive bounds on a numeric generation setting; at least one bound is required."""

    minimum: Annotated[float, Field(allow_inf_nan=False)] | None = None
    maximum: Annotated[float, Field(allow_inf_nan=False)] | None = None

    @model_validator(mode="after")
    def ordered(self) -> Self:
        """Require a bound and a nonempty interval."""
        if self.minimum is None and self.maximum is None:
            raise ValueError("set a minimum, a maximum, or both")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("minimum cannot exceed maximum")
        return self

    def contains(self, value: float) -> bool:
        """Return whether ``value`` lies within the bounds."""
        return (self.minimum is None or value >= self.minimum) and (
            self.maximum is None or value <= self.maximum
        )


class EffortBounds(Contract):
    """Inclusive range on the ordered reasoning effort scale."""

    minimum: ReasoningEffort | None = None
    maximum: ReasoningEffort | None = None

    @model_validator(mode="after")
    def ordered(self) -> Self:
        """Require a bound and a nonempty range."""
        if self.minimum is None and self.maximum is None:
            raise ValueError("set a minimum, a maximum, or both")
        if (
            self.minimum is not None
            and self.maximum is not None
            and self.minimum.level > self.maximum.level
        ):
            raise ValueError("minimum effort cannot exceed maximum effort")
        return self

    def contains(self, value: ReasoningEffort) -> bool:
        """Return whether ``value`` lies within the range."""
        return (self.minimum is None or value.level >= self.minimum.level) and (
            self.maximum is None or value.level <= self.maximum.level
        )


class GenerationRequirements(Contract):
    """Hard bounds on a deployment's configured ``GenerationSettings``.

    A bound is met only by a configured value inside it; a deployment that does not set the
    parameter is rejected as unknown. ``seed_required`` keeps only deployments that send a
    fixed seed.
    """

    reasoning_effort: EffortBounds | None = None
    reasoning_budget_tokens: ParameterBounds | None = None
    temperature: ParameterBounds | None = None
    top_p: ParameterBounds | None = None
    top_k: ParameterBounds | None = None
    frequency_penalty: ParameterBounds | None = None
    presence_penalty: ParameterBounds | None = None
    seed_required: bool = False


class LLMRequirements(Contract):
    """The model capabilities, data modalities, workload, and task evidence to use.

    ``required_concurrency`` is the number of concurrent requests the workload needs; a
    deployment qualifies only when its known capacity is at least this value.
    ``min_knowledge_cutoff`` keeps deployments whose declared training cutoff is that date or
    later.
    """

    capabilities: frozenset[CapabilityId] = frozenset()
    preferred_capabilities: frozenset[CapabilityId] = frozenset()
    allow_inferred_capabilities: bool = False
    modalities: Modalities = Field(default_factory=Modalities)
    minimum_context_window: TokenCapacity | None = None
    tokens: TokenEstimate | None = None
    required_concurrency: Concurrency | None = None
    generation: GenerationRequirements = Field(default_factory=GenerationRequirements)
    min_knowledge_cutoff: date | None = None
    benchmark: Identifier | None = None
    data_classification: Identifier | None = None

    @model_validator(mode="after")
    def disjoint_capabilities(self) -> Self:
        """Required and preferred capability sets cannot overlap."""
        if self.capabilities & self.preferred_capabilities:
            raise ValueError("required and preferred capabilities must be disjoint")
        return self


class UnknownContextPolicy(StrEnum):
    """Whether an unverified context limit is fatal or explicitly allowed."""

    REJECT = "reject"
    ALLOW = "allow"


class FreshnessPolicy(Contract):
    """Maximum evidence ages; ``None`` sets no age limit for that kind of evidence.

    Evidence is fresh when ``evaluated_at - observed_at`` is at most the configured age.
    Observations later than ``evaluated_at + max_future_skew`` are future-dated and never
    used. Stale and future-dated evidence is reported but treated as missing.
    """

    max_availability_age: PositiveDuration | None = None
    max_performance_age: PositiveDuration | None = None
    max_benchmark_age: PositiveDuration | None = None
    max_future_skew: NonNegativeDuration = timedelta(0)


class SelectionConstraints(Contract):
    """Hard limits checked before ranking; unknown cost or latency cannot pass a limit."""

    max_estimated_cost: Money | None = None
    cost_currency: Currency = "USD"
    max_latency_ms: NonNegative | None = None
    min_quality: UnitInterval | None = None
    require_available: bool = False
    allowed_model_ids: frozenset[Identifier] = frozenset()
    denied_model_ids: frozenset[Identifier] = frozenset()
    approved_versions: frozenset[Identifier] = frozenset()
    allowed_data_classifications: frozenset[Identifier] = frozenset()
    required_location: Identifier | None = None
    local_or_on_premises: bool = False
    unknown_context: UnknownContextPolicy = UnknownContextPolicy.REJECT
    metric_sources: frozenset[EvidenceSource] = frozenset(
        {EvidenceSource.MEASURED, EvidenceSource.ESTIMATED, EvidenceSource.DECLARED}
    )
    freshness: FreshnessPolicy = Field(default_factory=FreshnessPolicy)


class RejectionCode(StrEnum):
    """Machine-readable reason a candidate was rejected."""

    FILTER = "filter_mismatch"
    CAPABILITY = "missing_capability"
    MODALITY = "incompatible_modality"
    UNAVAILABLE = "unavailable"
    UNKNOWN_METRIC = "unknown_metric"
    STALE_EVIDENCE = "stale_evidence"
    FUTURE_EVIDENCE = "future_evidence"
    METRIC_LIMIT = "metric_limit"
    CURRENCY = "currency_mismatch"
    GOVERNANCE = "governance_constraint"
    CUSTOM_POLICY = "custom_policy"


class CheckStatus(StrEnum):
    """Outcome of an evaluated constraint, even when missing data is permitted."""

    PASSED = "passed"
    REJECTED = "rejected"
    UNKNOWN_ALLOWED = "unknown_allowed"


class ConstraintCheck(Contract):
    """Audit entry for a constraint applied to a candidate."""

    field: str
    status: CheckStatus


class RejectionReason(Contract):
    """An ineligibility reason and the exact field or rule that caused it."""

    code: RejectionCode
    field: str


class Metric(StrEnum):
    """Comparable quantities used in ranking."""

    QUALITY = "quality"
    COST = "cost"
    LATENCY = "latency"
    CONTEXT = "context"
    THROUGHPUT = "throughput"


class MetricValue(Contract):
    """One comparable, known ranking input."""

    metric: Metric
    value: NonNegative | Annotated[Decimal, Field(ge=0)]


class CostEstimate(Contract):
    """Exact token cost breakdown, excluding unmodeled billing dimensions."""

    currency: Currency
    input_cost: Decimal
    cached_input_cost: Decimal
    output_cost: Decimal
    total: Decimal
    pricing_source: Identifier
    effective_date: date
    unit: PricingUnit


class CostStatus(StrEnum):
    """Why token cost is comparable or not for this request.

    ``PRICING_NOT_EFFECTIVE`` means the profile's rates take effect after the evaluation's
    UTC date, so no current cost is known.
    """

    KNOWN = "known"
    NO_TOKEN_ESTIMATE = "no_token_estimate"  # noqa: S105 -- status, not a credential
    NO_PRICING = "no_pricing"
    PRICING_NOT_EFFECTIVE = "pricing_not_effective"
    MISSING_RATE = "missing_rate"
    CURRENCY_MISMATCH = "currency_mismatch"


class CapabilityMatch(Contract):
    """Support and eligibility for one requested capability."""

    id: CapabilityId
    support: CapabilitySupport
    matched: bool


class FreshnessStatus(StrEnum):
    """Whether an evaluation input rests on current evidence."""

    FRESH = "fresh"
    STALE = "stale"
    FUTURE = "future"
    MISSING = "missing"


class EvidenceFreshness(Contract):
    """Freshness of the observation behind one input, or of the newest one rejected as unusable."""

    field: str
    status: FreshnessStatus
    observed_at: UtcDatetime | None
    age: timedelta | None
    max_age: timedelta | None


class ConcurrencySource(StrEnum):
    """Where a deployment's concurrency capacity came from."""

    DEPLOYMENT_LIMIT = "deployment_limit"
    PERFORMANCE_EVIDENCE = "performance_evidence"
    UNKNOWN = "unknown"


class ConcurrencyCheck(Contract):
    """Requested concurrency compared with the deployment's known capacity."""

    required: int
    capacity: int | None
    source: ConcurrencySource
    status: CheckStatus


class DecisionEvidence(Contract):
    """Serializable evaluation inputs and provenance; excludes custom metadata."""

    metrics: tuple[MetricValue, ...]
    unknown_metrics: frozenset[Metric]
    capabilities: tuple[CapabilityMatch, ...]
    matched_preferred_capabilities: frozenset[CapabilityId]
    availability: AvailabilityStatus
    availability_evidence: AvailabilityEvidence | None
    cost_status: CostStatus
    estimated_cost: CostEstimate | None
    context_tokens: int | None
    context_window: int | None
    requested_output_tokens: int | None
    max_output_tokens: int | None
    generation: GenerationSettings
    knowledge_cutoff: date | None
    concurrency: ConcurrencyCheck | None
    benchmark: BenchmarkEvidence | None
    performance: tuple[PerformanceEvidence, ...]
    freshness: tuple[EvidenceFreshness, ...]


class PolicyRequest(Contract):
    """A detached copy of profile and evaluation data, never a live model."""

    profile: LLMProfile
    lifecycle: Lifecycle
    task: Identifier | None
    requirements: LLMRequirements
    constraints: SelectionConstraints
    evidence: DecisionEvidence


class CustomPolicy(Contract):
    """An application policy must return true to permit a candidate."""

    id: Identifier
    check: Callable[[PolicyRequest], bool] = Field(exclude=True, repr=False)


class EvaluationOptions(Contract):
    """Shared task, filters, requirements, and policy for candidate eligibility.

    ``evaluated_at`` is the time evidence freshness and pricing effective dates are judged
    against; when omitted, each operation uses the current UTC time once for all of its
    candidates.
    """

    task: Identifier | None = None
    filters: ModelFilter = Field(default_factory=ModelFilter)
    requirements: LLMRequirements = Field(default_factory=LLMRequirements)
    constraints: SelectionConstraints = Field(default_factory=SelectionConstraints)
    custom_policy: CustomPolicy | None = None
    evaluated_at: UtcDatetime | None = None

    @model_validator(mode="after")
    def quality_needs_benchmark(self) -> Self:
        """A quality threshold needs an explicit benchmark."""
        if self.constraints.min_quality is not None and self.requirements.benchmark is None:
            raise ValueError("a minimum quality requires an explicit benchmark")
        return self


class ModelDiscoveryRequest(ModelListRequest, EvaluationOptions):
    """Find eligible deployments without ranking them."""


class ModelEvaluationRequest(EvaluationOptions):
    """Evaluate an exact deployment without ranking it."""

    key: ModelKey


class ModelEvaluationResult(Contract):
    """Eligibility, applied checks, and evidence for one exact deployment."""

    key: ModelKey
    evaluated_at: UtcDatetime
    evidence: DecisionEvidence
    checks: tuple[ConstraintCheck, ...]
    rejections: tuple[RejectionReason, ...]
    eligible: bool

    @model_validator(mode="after")
    def consistent_eligibility(self) -> Self:
        """Require eligibility exactly when there are no rejection reasons."""
        if self.eligible == bool(self.rejections):
            raise ValueError("eligibility must agree with the rejection reasons")
        return self


class ModelDiscoveryResult(Contract):
    """One page of eligible deployments with their evaluation evidence."""

    matches: tuple[ModelEvaluationResult, ...]
    total: int


class Strategy(StrEnum):
    """Built-in ranking strategies."""

    QUALITY_FIRST = "quality_first"
    COST_FIRST = "cost_first"
    LATENCY_FIRST = "latency_first"
    BALANCED = "balanced"
    CAPABILITY_FIRST = "capability_first"
    WEIGHTED = "weighted"


class MissingMetricPolicy(StrEnum):
    """How ranking handles missing weighted dimensions."""

    LAST = "last"
    IGNORE = "ignore"
    REJECT = "reject"


class SoftPreferences(Contract):
    """Relative weights; none can override a hard constraint."""

    quality: NonNegative = 0
    cost: NonNegative = 0
    latency: NonNegative = 0
    context: NonNegative = 0
    throughput: NonNegative = 0
    capabilities: NonNegative = 0


class ModelSelectionRequest(EvaluationOptions):
    """Eligibility options and a bounded ranking policy.

    ``history`` adds recorded execution outcomes for ``task`` as a ranking dimension among
    eligible deployments; it never changes eligibility. Without it, selection uses only
    profile and external evidence (cold start).
    """

    strategy: Strategy = Strategy.BALANCED
    weights: SoftPreferences | None = None
    missing_metrics: MissingMetricPolicy = MissingMetricPolicy.LAST
    candidate_limit: Annotated[int, Field(ge=1, le=100_000)] = 10_000
    history: HistoricalFeedback | None = None

    @model_validator(mode="after")
    def validate_ranking(self) -> Self:
        """Require weights only for weighted ranking and capabilities for capability-first."""
        if self.history is not None and self.history.history.task != self.task:
            raise ValueError("feedback history must belong to the requested task")
        if self.strategy == Strategy.WEIGHTED:
            if self.weights is None or not any(self.weights.model_dump().values()):
                raise ValueError("weighted strategy requires at least one positive weight")
        elif self.weights is not None:
            raise ValueError("weights are only supported by the weighted strategy")
        if (
            self.strategy == Strategy.CAPABILITY_FIRST
            or (self.weights is not None and self.weights.capabilities > 0)
        ) and not self.requirements.preferred_capabilities:
            raise ValueError("capability ranking requires preferred capabilities")
        return self


class ScoreContribution(Contract):
    """A known dimension's weighted-ranking inputs, before aggregation."""

    dimension: str
    utility: UnitInterval
    weight: NonNegative


class CandidateScore(Contract):
    """Eligible deployment with a live reference and serializable ranking evidence.

    ``known_weight`` sums the weights of known profile and evidence dimensions; historical
    feedback is excluded from it, so a deployment without history is never ranked last for
    that reason alone. ``feedback`` is set when the request supplied history.
    """

    model: object = Field(exclude=True, repr=False)
    evaluation: ModelEvaluationResult
    score: UnitInterval | None
    rank: int
    contributions: tuple[ScoreContribution, ...]
    known_weight: NonNegative
    feedback: FeedbackSummary | None = None
    explanation: str

    @property
    def key(self) -> ModelKey:
        """Return the candidate's exact deployment key."""
        return self.evaluation.key


class ModelSelectionResult(Contract):
    """Selected deployment or none, plus ranked alternatives and rejection evidence.

    ``feedback_influenced`` is true when historical feedback changed the order of the
    eligible deployments compared with ranking without it.
    """

    selected: CandidateScore | None
    alternatives: tuple[CandidateScore, ...]
    rejected: tuple[ModelEvaluationResult, ...]
    strategy: Strategy
    weights: SoftPreferences
    missing_metrics: MissingMetricPolicy
    custom_policy: Identifier | None
    task: Identifier | None
    requirements: LLMRequirements
    constraints: SelectionConstraints
    filters: ModelFilter
    evaluated_at: UtcDatetime
    feedback_influenced: bool = False
    explanation: str
