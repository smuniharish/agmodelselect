"""Serializable registry, discovery, evaluation, and selection contracts."""

from enum import StrEnum
from typing import TYPE_CHECKING, Annotated, Self, TypeAlias

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    model_validator,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

Identifier = Annotated[
    str, StringConstraints(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")
]
CapabilityId = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        max_length=128,
        pattern=r"^[a-zA-Z][a-zA-Z0-9]*(?:[._-][a-zA-Z0-9]+)*$",
    ),
]
NonNegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]
UnitInterval = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]

_CREDENTIAL_KEYS = frozenset(
    {
        "apikey",
        "accesstoken",
        "authorization",
        "clientsecret",
        "password",
        "privatekey",
        "refreshtoken",
        "secretkey",
    }
)


def _noncredential_metadata(data: dict[str, JsonValue]) -> dict[str, JsonValue]:
    pending: list[dict[str, JsonValue] | list[JsonValue]] = [data]
    while pending:
        node = pending.pop()
        values: Iterable[JsonValue] = node
        if isinstance(node, dict):
            for key in node:
                normalized = "".join(char for char in key.casefold() if char.isalnum())
                if normalized in _CREDENTIAL_KEYS:
                    raise ValueError("credential fields are not allowed in descriptor metadata")
            values = node.values()
        pending.extend(value for value in values if isinstance(value, (dict, list)))
    return data


Metadata: TypeAlias = Annotated[dict[str, JsonValue], AfterValidator(_noncredential_metadata)]


class Contract(BaseModel):
    """Immutable, strictly validated base for public contracts."""

    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


class Category(StrEnum):
    """Model categories; each selects a category-specific execution contract."""

    LANGUAGE = "language"
    REASONING = "reasoning"
    EMBEDDING = "embedding"
    RERANKING = "reranking"


class Lifecycle(StrEnum):
    """Registry lifecycle states, distinct from live provider health."""

    REGISTERED = "registered"
    VALIDATED = "validated"
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    DEGRADED = "degraded"
    DISABLED = "disabled"
    UNREGISTERED = "unregistered"


class Modality(StrEnum):
    """Input and output data modalities."""

    TEXT = "text"
    VECTOR = "vector"
    JSON = "json"


class StandardCapability(StrEnum):
    """Normalized capability identifiers; custom identifiers are also accepted."""

    GENERATE_TEXT = "text.generate"
    REASON = "text.reason"
    EMBED_TEXT = "text.embed"
    RERANK_TEXT = "text.rerank"


class Modalities(Contract):
    """Input and output modalities supported or required."""

    inputs: frozenset[Modality] = frozenset()
    outputs: frozenset[Modality] = frozenset()

    def covers(self, required: "Modalities") -> bool:
        """Return whether these modalities include every ``required`` modality."""
        return required.inputs <= self.inputs and required.outputs <= self.outputs


class ProviderMetadata(Contract):
    """Provider identity without credentials."""

    name: Identifier
    endpoint_region: Identifier | None = None


class FrameworkMetadata(Contract):
    """Framework identity and optional version."""

    name: Identifier
    version: Identifier | None = None


class Capability(Contract):
    """Normalized capability with category association and modality requirements."""

    id: CapabilityId
    categories: frozenset[Category] = frozenset()
    description: str | None = None
    modalities: Modalities = Field(default_factory=Modalities)
    metadata: Metadata = Field(default_factory=dict, repr=False)


class CapabilityRequirements(Contract):
    """Required capabilities filter candidates; optional ones only add evidence."""

    required: frozenset[CapabilityId] = frozenset()
    optional: frozenset[CapabilityId] = frozenset()

    @model_validator(mode="after")
    def disjoint(self) -> Self:
        """Reject capabilities listed as both required and optional."""
        if self.required & self.optional:
            raise ValueError("required and optional capabilities must be disjoint")
        return self


class Metric(StrEnum):
    """Measurable quantities used by constraints and ranking."""

    QUALITY = "quality"
    COST = "cost"
    LATENCY = "latency"
    MEMORY = "memory"


class EvidenceSource(StrEnum):
    """Whether a metric value was declared, estimated, or measured."""

    DECLARED = "declared"
    ESTIMATED = "estimated"
    MEASURED = "measured"


class EvaluationMetric(Contract):
    """One metric value with its evidence source and optional task scope."""

    metric: Metric
    value: NonNegative
    source: EvidenceSource
    task: Identifier | None = None
    reference: Identifier | None = None

    @model_validator(mode="after")
    def quality_range(self) -> Self:
        """Require quality values in ``[0, 1]``."""
        if self.metric == Metric.QUALITY and self.value > 1:
            raise ValueError("quality must be in [0, 1]")
        return self


class ModelKey(Contract):
    """Exact model identity: ID plus optional version."""

    id: Identifier
    version: Identifier | None = None


def _key_order(key: ModelKey) -> tuple[str, str]:
    return key.id, key.version or ""


class ModelDescriptor(Contract):
    """Serializable model metadata; never holds a live model object."""

    key: ModelKey
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]
    category: Category
    provider: ProviderMetadata | None = None
    framework: FrameworkMetadata | None = None
    capabilities: tuple[Capability, ...] = ()
    modalities: Modalities = Modalities()
    metadata: Metadata = Field(default_factory=dict, repr=False)
    requires_resources: frozenset[Identifier] = frozenset()
    tags: frozenset[Identifier] = frozenset()
    description: str | None = None
    metrics: tuple[EvaluationMetric, ...] = ()

    @model_validator(mode="after")
    def compatibility(self) -> Self:
        """Validate category, capability, modality, and metric consistency."""
        if len({cap.id for cap in self.capabilities}) != len(self.capabilities):
            raise ValueError("capability IDs must be unique")
        for cap in self.capabilities:
            if cap.categories and self.category not in cap.categories:
                raise ValueError("capability does not support the model category")
            if not self.modalities.covers(cap.modalities):
                raise ValueError("model modalities do not cover capability requirements")
        slots = {(item.metric, item.source, item.task) for item in self.metrics}
        if len(slots) != len(self.metrics):
            raise ValueError("metric evidence slots must be unique")
        return self


class ModelRecord(Contract):
    """Descriptor with its current lifecycle state."""

    descriptor: ModelDescriptor
    lifecycle: Lifecycle


class ModelGetRequest(Contract):
    """Retrieve one model by exact key."""

    key: ModelKey


class ModelGetResult(Contract):
    """A model record and whether an execution contract is attached."""

    model: ModelRecord
    execution_attached: bool


class HardConstraints(Contract):
    """Mandatory limits; unknown metrics never satisfy a configured limit."""

    min_quality: UnitInterval | None = None
    max_cost: NonNegative | None = None
    max_latency: NonNegative | None = None
    max_memory: NonNegative | None = None
    available_resources: frozenset[Identifier] = frozenset()
    require_healthy: bool = False
    require_execution: bool = False
    metric_sources: frozenset[EvidenceSource] = frozenset(EvidenceSource)


class ModelFilter(Contract):
    """Metadata filters shared by listing, discovery, and evaluation."""

    categories: frozenset[Category] = frozenset()
    capabilities: CapabilityRequirements = Field(default_factory=CapabilityRequirements)
    providers: frozenset[Identifier] = frozenset()
    frameworks: frozenset[Identifier] = frozenset()
    modalities: Modalities = Field(default_factory=Modalities)
    lifecycles: frozenset[Lifecycle] = frozenset()
    tags: frozenset[Identifier] = frozenset()
    metadata: dict[str, JsonValue] = Field(default_factory=dict, repr=False)


class ModelListRequest(Contract):
    """Filtered, paginated registry listing."""

    filters: ModelFilter = Field(default_factory=ModelFilter)
    offset: Annotated[int, Field(ge=0)] = 0
    limit: Annotated[int, Field(ge=1, le=10_000)] = 100


class ModelListResult(Contract):
    """One page of matching records and the total match count."""

    models: tuple[ModelRecord, ...]
    total: int


class ModelDiscoveryRequest(ModelListRequest):
    """Listing that can also enforce hard constraints."""

    constraints: HardConstraints | None = None
    task: Identifier | None = None


class DiscoveryMatch(Contract):
    """A discovered model and the requested capabilities it provides."""

    model: ModelRecord
    matched_capabilities: frozenset[CapabilityId]
    execution_attached: bool


class ModelDiscoveryResult(Contract):
    """One page of discovery matches and the total match count."""

    matches: tuple[DiscoveryMatch, ...]
    total: int


class ModelRequirements(Contract):
    """Filters, hard constraints, and task scope for evaluation and selection."""

    filters: ModelFilter = Field(default_factory=ModelFilter)
    constraints: HardConstraints = Field(default_factory=HardConstraints)
    task: Identifier | None = None


class RejectionCode(StrEnum):
    """Machine-readable reasons a model is ineligible."""

    FILTER = "filter_mismatch"
    CAPABILITY = "missing_capability"
    MODALITY = "incompatible_modality"
    UNAVAILABLE = "unavailable"
    HEALTH = "health_not_confirmed"
    EXECUTION = "execution_not_attached"
    RESOURCE = "resource_unavailable"
    UNKNOWN_METRIC = "unknown_metric"
    METRIC_LIMIT = "metric_limit"


class RejectionReason(Contract):
    """One ineligibility reason and the field that caused it."""

    code: RejectionCode
    field: str


class DecisionEvidence(Contract):
    """Metrics used, metrics unknown, and matched optional capabilities."""

    metrics: tuple[EvaluationMetric, ...]
    unknown_metrics: frozenset[Metric]
    matched_optional_capabilities: frozenset[CapabilityId]
    execution_attached: bool


class ModelEvaluationRequest(ModelGetRequest):
    """Evaluate one model against requirements."""

    requirements: ModelRequirements = Field(default_factory=ModelRequirements)


class ModelEvaluationResult(Contract):
    """Eligibility, rejection reasons, and supporting evidence for one model."""

    model: ModelRecord
    evidence: DecisionEvidence
    rejections: tuple[RejectionReason, ...]
    eligible: bool

    @model_validator(mode="after")
    def consistent_eligibility(self) -> Self:
        """Require eligibility exactly when no rejections exist."""
        if self.eligible == bool(self.rejections):
            raise ValueError("eligibility must agree with the rejection reasons")
        return self


class Strategy(StrEnum):
    """Built-in ranking strategies."""

    QUALITY = "best_quality"
    COST = "lowest_cost"
    LATENCY = "lowest_latency"
    BALANCED = "balanced"
    CAPABILITY = "capability_first"
    WEIGHTED = "weighted"


class MissingMetricPolicy(StrEnum):
    """How ranking treats metrics a strategy weights but a model lacks."""

    LAST = "last"
    IGNORE = "ignore"
    REJECT = "reject"


class SoftPreferences(Contract):
    """Relative ranking weights; they never override hard constraints."""

    quality: NonNegative = 0
    cost: NonNegative = 0
    latency: NonNegative = 0
    memory: NonNegative = 0
    capabilities: NonNegative = 0


class SelectionPolicy(Contract):
    """Ranking strategy, missing-metric policy, and optional custom weights."""

    strategy: Strategy = Strategy.BALANCED
    missing_metrics: MissingMetricPolicy = MissingMetricPolicy.LAST
    weights: SoftPreferences | None = None

    @model_validator(mode="after")
    def validate_weights(self) -> Self:
        """Require weights for, and only for, the weighted strategy."""
        if self.strategy == Strategy.WEIGHTED:
            if self.weights is None or not any(self.weights.model_dump().values()):
                raise ValueError("weighted strategy requires at least one positive weight")
        elif self.weights is not None:
            raise ValueError("weights are only supported by the weighted strategy")
        return self


class FallbackPolicy(Contract):
    """Maximum number of ranked alternatives to include in an execution plan."""

    max_alternatives: Annotated[int, Field(ge=0, le=10)] = 0


class ExecutionTarget(Contract):
    """Model key pinned to the registry revision that was selected."""

    key: ModelKey
    revision: Identifier


class ExecutionPlan(Contract):
    """Selected primary target plus explicitly authorized fallback targets."""

    primary: ExecutionTarget
    alternatives: tuple[ExecutionTarget, ...] = Field(default=(), max_length=10)

    @model_validator(mode="after")
    def unique_targets(self) -> Self:
        """Reject duplicate targets to prevent fallback loops."""
        keys = {(entry.key.id, entry.key.version) for entry in (self.primary, *self.alternatives)}
        if len(keys) != 1 + len(self.alternatives):
            raise ValueError("execution plan targets must be unique")
        return self


class ModelSelectionRequest(Contract):
    """Requirements, ranking policy, fallback policy, and candidate bound."""

    requirements: ModelRequirements = Field(default_factory=ModelRequirements)
    policy: SelectionPolicy = Field(default_factory=SelectionPolicy)
    fallback: FallbackPolicy = Field(default_factory=FallbackPolicy)
    candidate_limit: Annotated[int, Field(ge=1, le=100_000)] = 10_000


class CandidateScore(Contract):
    """Eligible candidate with its rank and score, if any metric was known."""

    evaluation: ModelEvaluationResult
    score: UnitInterval | None
    rank: int


class ModelSelectionResult(Contract):
    """Selected model or none, alternatives, rejections, plan, and explanation."""

    selected: CandidateScore | None
    alternatives: tuple[CandidateScore, ...]
    rejected: tuple[ModelEvaluationResult, ...]
    plan: ExecutionPlan | None
    strategy: Strategy
    explanation: str
