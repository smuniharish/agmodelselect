"""Normalized, serializable LLM deployment profiles."""

from abc import ABC, abstractmethod
from datetime import date
from enum import StrEnum
from typing import Self

from pydantic import Field, model_validator

from ._types import (
    CapabilityId,
    Concurrency,
    Contract,
    Currency,
    Identifier,
    Metadata,
    Name,
    TokenCapacity,
)
from .evidence import AvailabilityStatus, Money, PerformanceEvidence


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
    """Supplied token rates; zero is an explicit rate, never a default."""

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


class LLMProfile(Contract):
    """Normalized deployment metadata; never contains a live model object."""

    model_id: Identifier
    name: Name
    version: Identifier | None = None
    deployment: Identifier | None = None
    capabilities: tuple[Capability, ...] = ()
    context_window: TokenCapacity | None = None
    max_output_tokens: TokenCapacity | None = None
    modalities: Modalities = Field(default_factory=Modalities)
    pricing: PricingProfile | None = None
    performance: tuple[PerformanceEvidence, ...] = ()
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
        """Reject duplicate capabilities and inconsistent token limits."""
        if len({cap.id for cap in self.capabilities}) != len(self.capabilities):
            raise ValueError("capability IDs must be unique")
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
