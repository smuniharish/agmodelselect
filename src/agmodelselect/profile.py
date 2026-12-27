"""Normalized, serializable LLM deployment profiles."""

from abc import ABC, abstractmethod
from datetime import date
from enum import StrEnum
from typing import Annotated, Self

from pydantic import Field, StringConstraints, model_validator

from ._types import (
    CapabilityId,
    Concurrency,
    Contract,
    Currency,
    Identifier,
    Metadata,
    Name,
    TokenCapacity,
    TokenCount,
    UnitInterval,
)
from .evidence import AvailabilityStatus, BenchmarkEvidence, Money, PerformanceEvidence


class ModelKey(Contract):
    """Identify one deployment of a model version, not just the underlying model."""

    id: Identifier
    version: Identifier | None = None
    deployment: Identifier | None = None


def _key_order(key: ModelKey) -> tuple[str, str, str]:
    return key.id, key.version or "", key.deployment or ""


class Lifecycle(StrEnum):
    """Administrative registry state, independent of availability."""

    REGISTERED = "registered"
    DISABLED = "disabled"
    UNREGISTERED = "unregistered"


class Modality(StrEnum):
    """Common LLM input and output modalities."""

    TEXT = "text"
    IMAGE = "image"
    AUDIO = "audio"
    VIDEO = "video"
    JSON = "json"


class Modalities(Contract):
    """Supported or required input and output modalities."""

    inputs: frozenset[Modality] = frozenset()
    outputs: frozenset[Modality] = frozenset()

    def covers(self, required: "Modalities") -> bool:
        """Return whether these modalities include all requested modalities."""
        return required.inputs <= self.inputs and required.outputs <= self.outputs


class CapabilitySupport(StrEnum):
    """How support was established, or whether it is absent or unknown."""

    DECLARED = "declared"
    INFERRED = "inferred"
    UNSUPPORTED = "unsupported"
    UNKNOWN = "unknown"


class Capability(Contract):
    """An extensible capability identifier and its supplied support status."""

    id: CapabilityId
    support: CapabilitySupport = CapabilitySupport.DECLARED
    metadata: Metadata = Field(default_factory=dict, repr=False)


class PricingUnit(StrEnum):
    """Number of tokens covered by the quoted price."""

    PER_TOKEN = "per_token"  # noqa: S105 -- pricing unit
    PER_MILLION_TOKENS = "per_million_tokens"


class PricingProfile(Contract):
    """Supplied token rates; zero is an explicit rate, never a default.

    The rates apply from the start of ``effective_date`` in UTC. Before then, cost is unknown
    (``pricing_not_effective``) and cannot pass a cost limit. The application keeps rates
    current: AGModelSelect never assumes they changed, and every `CostEstimate` reports the
    ``effective_date`` it used, so outdated rates can be detected.
    """

    currency: Currency
    input_token_price: Money | None = None
    output_token_price: Money | None = None
    cached_input_token_price: Money | None = None
    unit: PricingUnit = PricingUnit.PER_MILLION_TOKENS
    source: Identifier
    effective_date: date
    metadata: Metadata = Field(default_factory=dict, repr=False)


class DeploymentKind(StrEnum):
    """Where the model is operated, independently of its provider."""

    HOSTED = "hosted"
    LOCAL = "local"
    ON_PREMISES = "on_premises"


class DeploymentLimits(Contract):
    """Declared governance attributes and deployment limits.

    ``max_concurrency`` is the configured number of concurrent requests the deployment
    accepts. When set, it takes precedence over ``concurrency_limit`` performance evidence.
    """

    location: Identifier | None = None
    deployment_kind: DeploymentKind | None = None
    allowed_data_classifications: frozenset[Identifier] = frozenset()
    max_concurrency: Concurrency | None = None


class ReasoningEffort(StrEnum):
    """Ordered reasoning budget, from no reasoning to the maximum.

    Covers OpenAI ``reasoning.effort``, Anthropic ``effort`` and Gemini ``thinking_level``;
    each provider and model accepts its own subset.
    """

    NONE = "none"
    MINIMAL = "minimal"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    XHIGH = "xhigh"
    MAX = "max"

    @property
    def level(self) -> int:
        """Position on the scale, from ``none`` (0) to ``max`` (6)."""
        return _EFFORT_LEVELS[self]


_EFFORT_LEVELS = {effort: level for level, effort in enumerate(ReasoningEffort)}

Temperature = Annotated[float, Field(ge=0, le=2, allow_inf_nan=False)]
Penalty = Annotated[float, Field(ge=-2, le=2, allow_inf_nan=False)]
TopK = Annotated[int, Field(strict=True, ge=1, le=1_000_000)]
Seed = Annotated[int, Field(strict=True, ge=-(2**63), le=2**63 - 1)]


class GenerationSettings(Contract):
    """Generation settings the registered deployment is configured to send.

    AGModelSelect never applies them; it uses them to decide which deployment suits a task.
    ``None`` means the deployment does not set the parameter, either because the provider uses
    its own default or because the model does not accept it. ``reasoning_budget_tokens`` is the
    thinking budget (Anthropic ``budget_tokens``, Gemini ``thinking_budget``).
    """

    reasoning_effort: ReasoningEffort | None = None
    reasoning_budget_tokens: TokenCount | None = None
    temperature: Temperature | None = None
    top_p: UnitInterval | None = None
    top_k: TopK | None = None
    frequency_penalty: Penalty | None = None
    presence_penalty: Penalty | None = None
    seed: Seed | None = None


Description = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4096)
]


class LLMProfile(Contract):
    """Normalized deployment metadata; never contains a live model object.

    ``performance`` and ``benchmarks`` are declared evidence that ships with the profile; they
    compete with recorded evidence under the same freshness and source rules. A benchmark's
    ``model_version`` must match ``version`` when set.
    """

    model_id: Identifier
    name: Name
    version: Identifier | None = None
    deployment: Identifier | None = None
    provider: Identifier | None = None
    description: Description | None = None
    knowledge_cutoff: date | None = None
    capabilities: tuple[Capability, ...] = ()
    context_window: TokenCapacity | None = None
    max_output_tokens: TokenCapacity | None = None
    modalities: Modalities = Field(default_factory=Modalities)
    generation: GenerationSettings = Field(default_factory=GenerationSettings)
    pricing: PricingProfile | None = None
    performance: tuple[PerformanceEvidence, ...] = ()
    benchmarks: tuple[BenchmarkEvidence, ...] = ()
    availability: AvailabilityStatus = AvailabilityStatus.UNKNOWN
    limits: DeploymentLimits = Field(default_factory=DeploymentLimits)
    metadata: Metadata = Field(default_factory=dict, repr=False)
    tags: frozenset[Identifier] = frozenset()
    groups: frozenset[Identifier] = frozenset()

    @property
    def key(self) -> ModelKey:
        """Build the exact registry key for this profile."""
        return ModelKey(id=self.model_id, version=self.version, deployment=self.deployment)

    @model_validator(mode="after")
    def consistent_profile(self) -> Self:
        """Reject duplicate capabilities, inconsistent token limits and foreign benchmarks."""
        if len({cap.id for cap in self.capabilities}) != len(self.capabilities):
            raise ValueError("capability IDs must be unique")
        if any(
            item.model_version is not None and item.model_version != self.version
            for item in self.benchmarks
        ):
            raise ValueError("benchmark model version must match the profile version")
        if (
            self.context_window is not None
            and self.max_output_tokens is not None
            and self.max_output_tokens > self.context_window
        ):
            raise ValueError("max output tokens cannot exceed the context window")
        return self


class SelectableLLM(ABC):
    """Expose selection metadata and the original application-owned model."""

    @property
    @abstractmethod
    def profile(self) -> LLMProfile:
        """Return this deployment's normalized profile."""

    @property
    @abstractmethod
    def model(self) -> object:
        """Return the original user-owned object without adapting it."""
