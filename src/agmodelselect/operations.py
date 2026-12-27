"""Registry and external evidence request and response contracts."""

from collections.abc import Callable
from typing import Annotated, Self

from feedback_manager import FeedbackManager
from feedback_manager.api.scoped import TenantFeedbackManager
from pydantic import ConfigDict, Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from ._types import Contract, Identifier
from .evidence import EvidenceRecord
from .profile import Lifecycle, LLMProfile, ModelKey, SelectableLLM

Revision = Annotated[int, Field(strict=True, ge=1)]
"""Registration revision; starts at 1 and increases with every update."""


class ModelRecord(Contract):
    """Serializable deployment profile, administrative state, and revision.

    ``revision`` changes on each profile, lifecycle, or model update, not on evidence appends.
    """

    profile: LLMProfile
    lifecycle: Lifecycle
    revision: Revision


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
    """Replace a profile at its exact key, optionally replacing its reference or state.

    Set ``expected_revision`` to the revision last read; the update then fails with
    ``conflict`` if another writer changed the deployment first. Omit it to overwrite.
    """

    profile: LLMProfile
    model: object | None = Field(default=None, exclude=True, repr=False)
    lifecycle: Lifecycle | None = None
    expected_revision: Revision | None = None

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
    """Deployment and its retained history, oldest observation first (ties in ingestion order)."""

    evidence: tuple[EvidenceRecord, ...]


class ModelUnregistrationRequest(ModelGetRequest):
    """Remove a deployment and its history; ``expected_revision`` guards against stale removal."""

    expected_revision: Revision | None = None


class RecordEvidenceRequest(ModelGetRequest):
    """Append one external observation at an exact deployment key."""

    evidence: EvidenceRecord


class RefreshRequest(ModelGetRequest):
    """Append a batch of external observations atomically for one deployment."""

    evidence: Annotated[tuple[EvidenceRecord, ...], Field(min_length=1)]


class EvidenceReceipt(Contract):
    """Report records added, records dropped by retention, and the retained history size."""

    key: ModelKey
    appended: int
    evicted: int
    total: int


class EvidenceAdmissionRequest(Contract):
    """Detached copies of an evidence batch submitted for one deployment."""

    key: ModelKey
    evidence: tuple[EvidenceRecord, ...]


class EvidenceAdmissionPolicy(Contract):
    """An application rule that must return true before an evidence batch is stored.

    Use it to verify provenance the registry cannot check itself, such as allowed references
    or signatures. It runs once per batch, outside the registry lock, and receives copies.
    """

    id: Identifier
    check: Callable[[EvidenceAdmissionRequest], bool] = Field(exclude=True, repr=False)


class RegistrySettings(Contract):
    """Registry configuration and the Feedback Manager that stores outcome feedback.

    ``max_models`` bounds the number of registered deployments. ``max_evidence_records``
    bounds each deployment's retained history; when it is exceeded, the records with the
    oldest observation times are dropped. High-volume raw telemetry belongs in an external
    observability system. ``evidence_admission`` vets every evidence batch before storage.
    ``feedback_manager`` receives selection decisions and execution outcomes: a
    ``FeedbackManager``, or a ``TenantFeedbackManager`` from ``FeedbackManager.for_tenant`` to
    keep a tenant's feedback isolated. Its ``FeedbackManagerConfig.feedback_types`` must
    include `FEEDBACK_TYPES`, or ``AGModelSelect`` refuses it with ``invalid_contract``. A
    ``FeedbackManager`` reads and writes only records without a tenant; a tenant manager only
    its tenant's records. When omitted, a new in-memory ``FeedbackManager`` with those types is
    used.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    max_models: Annotated[int, Field(strict=True, ge=1, le=1_000_000)] = 10_000
    max_evidence_records: Annotated[int, Field(strict=True, ge=1, le=1_000_000)] = 1_000
    evidence_admission: EvidenceAdmissionPolicy | None = None
    feedback_manager: SkipJsonSchema[FeedbackManager | TenantFeedbackManager | None] = Field(
        default=None, exclude=True, repr=False
    )
