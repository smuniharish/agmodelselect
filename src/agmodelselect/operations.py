"""Requests for registry mutations, health, execution, and streaming."""

from collections.abc import AsyncGenerator, Callable
from typing import Annotated, Self

from pydantic import Field, model_validator

from .categories import ExecutionInput, ExecutionOutput
from .contracts import (
    Contract,
    ExecutionPlan,
    Lifecycle,
    ModelDescriptor,
    ModelGetRequest,
    ModelGetResult,
    ModelKey,
    ModelRecord,
    NonNegative,
)
from .errors import ErrorInfo


class ExecutionBinding(Contract):
    """Explicit callables for execution, streaming, and health probes."""

    executor: Callable[..., object] | None = Field(default=None, exclude=True, repr=False)
    async_executor: Callable[..., object] | None = Field(default=None, exclude=True, repr=False)
    streamer: Callable[..., AsyncGenerator[object, None]] | None = Field(
        default=None, exclude=True, repr=False
    )
    health_check: Callable[..., object] | None = Field(default=None, exclude=True, repr=False)

    @model_validator(mode="after")
    def nonempty(self) -> Self:
        """Require at least one callable."""
        if not any((self.executor, self.async_executor, self.streamer, self.health_check)):
            raise ValueError("an execution binding must provide at least one callable")
        return self


class ModelRegistrationRequest(Contract):
    """Descriptor with an optional live model or explicit binding."""

    descriptor: ModelDescriptor
    model: object | None = Field(default=None, exclude=True, repr=False)
    binding: ExecutionBinding | None = Field(default=None, exclude=True, repr=False)


class ModelRegistrationResult(ModelGetResult):
    """Registered record and whether execution is attached."""


class ModelUpdateRequest(ModelRegistrationRequest):
    """Replace metadata at the same key; optionally replace or detach live references."""

    detach: bool = False

    @model_validator(mode="after")
    def valid_change(self) -> Self:
        """Reject detaching and attaching in one update."""
        if self.detach and (self.model is not None or self.binding is not None):
            raise ValueError("detaching and attaching are mutually exclusive")
        return self


class ModelUpdateResult(ModelGetResult):
    """Updated record and the lifecycle before the update."""

    previous_lifecycle: Lifecycle


class ModelUnregistrationRequest(ModelGetRequest):
    """Remove one model and release its live references."""


class ModelUnregistrationResult(Contract):
    """Final record in the unregistered state."""

    model: ModelRecord


class ModelLifecycleRequest(ModelGetRequest):
    """Move one model to a new lifecycle state."""

    state: Lifecycle


class ModelLifecycleResult(Contract):
    """Updated record and the previous lifecycle state."""

    model: ModelRecord
    previous: Lifecycle


TimeoutSeconds = Annotated[float, Field(gt=0, le=86_400, allow_inf_nan=False)]


class ModelHealthCheckRequest(ModelGetRequest):
    """Run the model's optional health probe within ``timeout`` seconds."""

    timeout: TimeoutSeconds = 5


class ModelHealthCheckResult(ModelLifecycleResult):
    """Health probe outcome; ``checked`` is false when no probe ran."""

    checked: bool
    error: ErrorInfo | None = None


class Usage(Contract):
    """Reported usage; absent values are unknown, never zero."""

    input_units: Annotated[int, Field(ge=0)] | None = None
    output_units: Annotated[int, Field(ge=0)] | None = None
    unit: str | None = None
    cost_usd: NonNegative | None = None

    @model_validator(mode="after")
    def named_units(self) -> Self:
        """Require a unit name for usage counts."""
        if (self.input_units is not None or self.output_units is not None) and not self.unit:
            raise ValueError("usage counts require a named unit")
        return self


class ModelOutput[OutputT: ExecutionOutput](Contract):
    """Category output with optional usage, returned by model callables."""

    output: OutputT = Field(repr=False)
    usage: Usage | None = None


class ExecutionOptions(Contract):
    """Timeout, retry, and fallback settings for one execution."""

    timeout: TimeoutSeconds | None = None
    max_attempts: Annotated[int, Field(ge=1, le=5)] = 1
    idempotent: bool = False
    allow_fallback: bool = False

    @model_validator(mode="after")
    def explicit_safety(self) -> Self:
        """Allow retries and fallback only for idempotent requests."""
        if (self.max_attempts > 1 or self.allow_fallback) and not self.idempotent:
            raise ValueError("retries and fallback require explicit idempotency")
        return self


class ModelExecutionRequest(Contract):
    """Execute one model key or one execution plan."""

    key: ModelKey | None = None
    plan: ExecutionPlan | None = None
    input: ExecutionInput = Field(repr=False)
    options: ExecutionOptions = ExecutionOptions()

    @model_validator(mode="after")
    def explicit_target(self) -> Self:
        """Require exactly one target; fallback requires a plan."""
        if (self.key is None) == (self.plan is None):
            raise ValueError("provide exactly one key or execution plan")
        if self.options.allow_fallback and self.plan is None:
            raise ValueError("fallback execution requires an explicit plan")
        return self


class ModelStreamRequest(ModelGetRequest):
    """Stream output from one model with an optional total timeout."""

    input: ExecutionInput = Field(repr=False)
    timeout: TimeoutSeconds | None = None


class ExecutionAttempt(Contract):
    """Duration and optional error of one attempt."""

    key: ModelKey
    duration_seconds: NonNegative
    error: ErrorInfo | None = None


class ExecutionMetadata(Contract):
    """Every attempt made and whether a fallback target answered."""

    attempts: tuple[ExecutionAttempt, ...]
    used_fallback: bool


class ModelExecutionResult(Contract):
    """Output or error, plus attempt metadata and usage."""

    key: ModelKey
    output: ExecutionOutput | None = Field(default=None, repr=False)
    error: ErrorInfo | None = None
    metadata: ExecutionMetadata
    usage: Usage | None = None

    @model_validator(mode="after")
    def outcome(self) -> Self:
        """Require exactly one of output and error."""
        if (self.output is None) == (self.error is None):
            raise ValueError("an execution result must contain exactly one outcome")
        return self
