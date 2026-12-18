import pytest
from pydantic import ValidationError

from agmodelselect import (
    Capability,
    CapabilityRequirements,
    Category,
    EmbeddingOutput,
    EvaluationMetric,
    EvidenceSource,
    ExecutionBinding,
    ExecutionOptions,
    ExecutionPlan,
    ExecutionTarget,
    LanguageInput,
    Metric,
    ModelDescriptor,
    ModelEvaluationResult,
    ModelExecutionRequest,
    ModelExecutionResult,
    ModelKey,
    ModelRegistrationRequest,
    ModelUpdateRequest,
    RerankingInput,
    SelectionPolicy,
    SoftPreferences,
    Strategy,
    Usage,
)

DESCRIPTOR = {"key": {"id": "m"}, "name": "m", "category": "language"}
QUALITY = {"metric": "quality", "value": 0.5, "source": "declared"}
NO_ATTEMPTS = {"attempts": [], "used_fallback": False}


def test_roundtrip_and_private_model_fields(descriptor, echo):
    request = ModelRegistrationRequest(
        descriptor=descriptor, model=echo, binding=ExecutionBinding(health_check=lambda _: None)
    )
    assert request.model_dump() == {"descriptor": descriptor.model_dump()}
    assert type(request).model_validate_json(request.model_dump_json()).model is None
    execution = ModelExecutionRequest(key=descriptor.key, input=LanguageInput(prompt="not-in-repr"))
    assert type(execution).model_validate_json(execution.model_dump_json()) == execution
    assert "not-in-repr" not in repr(execution)
    with pytest.raises(ValidationError):
        descriptor.name = "another name"


def test_capability_normalization_and_compatibility(descriptor):
    cap = Capability(id="  Vendor.Custom-Model  ", categories={Category.LANGUAGE})
    assert cap.id == "vendor.custom-model"
    assert CapabilityRequirements(required={"VENDOR.custom-model"}).required == {cap.id}
    with pytest.raises(ValidationError, match="disjoint"):
        CapabilityRequirements(required={"Vendor.Custom-Model"}, optional={cap.id})
    for capabilities in ([cap, cap], [Capability(id="embed", categories={Category.EMBEDDING})]):
        with pytest.raises(ValidationError):
            ModelDescriptor.model_validate(
                {**descriptor.model_dump(), "capabilities": capabilities}
            )
    with pytest.raises(ValidationError):
        Capability(id="unknown capability with spaces")


def test_common_credential_fields_are_not_serializable_descriptor_metadata(descriptor):
    with pytest.raises(ValidationError, match="credential fields") as error:
        ModelDescriptor.model_validate(
            {
                **descriptor.model_dump(),
                "metadata": {"outer": [{"X": {"api-key": "not-a-real-key"}}]},
            }
        )
    assert "not-a-real-key" not in str(error.value)
    with pytest.raises(ValidationError, match="credential fields"):
        Capability(id="custom.cap", metadata={"Private_Key": "not-a-key"})


@pytest.mark.parametrize(
    ("factory", "data"),
    [
        (LanguageInput, {"prompt": ""}),
        (EmbeddingOutput, {"vectors": ((float("nan"),),)}),
        (EmbeddingOutput, {"vectors": ((float("inf"),),)}),
        (RerankingInput, {"query": "q", "documents": ("doc",), "top_k": 2}),
        (RerankingInput, {"query": "q", "documents": ()}),
        (ExecutionBinding, {}),
        (ExecutionOptions, {"max_attempts": 2}),
        (ExecutionOptions, {"allow_fallback": True}),
        (ExecutionOptions, {"timeout": 0}),
        (SelectionPolicy, {"strategy": Strategy.WEIGHTED, "weights": SoftPreferences()}),
        (SelectionPolicy, {"weights": SoftPreferences(cost=1)}),
        (
            EvaluationMetric,
            {"metric": Metric.QUALITY, "value": 2, "source": EvidenceSource.MEASURED},
        ),
        (Usage, {"input_units": 1}),
        (ModelKey, {"id": "with spaces"}),
        (
            ModelDescriptor,
            {**DESCRIPTOR, "capabilities": [{"id": "text.embed", "categories": ["embedding"]}]},
        ),
        (
            ModelDescriptor,
            {
                **DESCRIPTOR,
                "capabilities": [{"id": "vectors", "modalities": {"inputs": ["vector"]}}],
            },
        ),
        (ModelDescriptor, {**DESCRIPTOR, "metrics": [QUALITY, QUALITY]}),
        (ModelUpdateRequest, {"descriptor": DESCRIPTOR, "detach": True, "model": object()}),
        (ModelExecutionResult, {"key": {"id": "m"}, "metadata": NO_ATTEMPTS}),
        (
            ModelExecutionResult,
            {
                "key": {"id": "m"},
                "metadata": NO_ATTEMPTS,
                "output": {"category": "language", "text": "done"},
                "error": {"code": "timeout", "message": "late"},
            },
        ),
        (
            ModelEvaluationResult,
            {
                "model": {"descriptor": DESCRIPTOR, "lifecycle": "registered"},
                "evidence": {
                    "metrics": [],
                    "unknown_metrics": [],
                    "matched_optional_capabilities": [],
                    "execution_attached": False,
                },
                "rejections": [],
                "eligible": False,
            },
        ),
    ],
)
def test_invalid_contracts(factory, data):
    with pytest.raises(ValidationError):
        factory.model_validate(data)


def test_execution_target_must_be_explicit_and_unique(descriptor):
    target = ExecutionTarget(key=descriptor.key, revision="revision")
    with pytest.raises(ValidationError):
        ExecutionPlan(primary=target, alternatives=(target,))
    with pytest.raises(ValidationError, match="exactly one"):
        ModelExecutionRequest(input=LanguageInput(prompt="hello"))
    with pytest.raises(ValidationError, match="fallback execution"):
        ModelExecutionRequest(
            key=descriptor.key,
            input=LanguageInput(prompt="hello"),
            options=ExecutionOptions(idempotent=True, allow_fallback=True),
        )
