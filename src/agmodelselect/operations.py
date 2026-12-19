"""Registry and external evidence request and response contracts."""

from typing import Annotated, Self

from pydantic import ConfigDict, Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from ._types import Contract
from .evidence import EvidenceRecord
from .profile import Lifecycle, LLMProfile, ModelKey, SelectableLLM


class ModelRecord(Contract):
    """Serializable deployment profile and administrative state."""

    profile: LLMProfile
    lifecycle: Lifecycle


class RegisteredModel(ModelRecord):
    """Registry record with an opaque, process-local model reference."""

    model: object = Field(exclude=True, repr=False)


class ModelRegistrationRequest(Contract):
    """Register a SelectableLLM or compose a profile with an existing model."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    candidate: SkipJsonSchema[SelectableLLM | None] = Field(default=None, exclude=True, repr=False)
    profile: LLMProfile | None = None
    model: object | None = Field(default=None, exclude=True, repr=False)

    @model_validator(mode="after")
    def registration_mode(self) -> Self:
        """Require exactly one complete registration mode."""
        if self.candidate is None:
            if self.profile is None or self.model is None:
                raise ValueError("registration requires a candidate or both profile and model")
        elif self.profile is not None or self.model is not None:
            raise ValueError("candidate cannot be combined with a profile or model")
        return self


class ModelUpdateRequest(Contract):
    """Replace a profile at its exact key, optionally replacing its reference or state."""

    profile: LLMProfile
    model: object | None = Field(default=None, exclude=True, repr=False)
    lifecycle: Lifecycle | None = None

    @model_validator(mode="after")
    def active_registry_state(self) -> Self:
        """Unregistration must go through the unregister operation."""
        if self.lifecycle == Lifecycle.UNREGISTERED:
            raise ValueError("use unregister to remove a model")
        return self


class ModelGetRequest(Contract):
    """Retrieve a deployment by exact ID, version, and deployment."""

    key: ModelKey


class ModelGetResult(RegisteredModel):
    """Deployment and its history in ingestion order."""

    evidence: tuple[EvidenceRecord, ...]


class ModelUnregistrationRequest(ModelGetRequest):
    """Remove a deployment and its history from this runtime."""


class RecordEvidenceRequest(ModelGetRequest):
    """Append one external observation at an exact deployment key."""

    evidence: EvidenceRecord


class RefreshRequest(ModelGetRequest):
    """Append a batch of external observations atomically for one deployment."""

    evidence: Annotated[tuple[EvidenceRecord, ...], Field(min_length=1)]


class EvidenceReceipt(Contract):
    """Report how many records were appended and the resulting history size."""

    key: ModelKey
    appended: int
    total: int
