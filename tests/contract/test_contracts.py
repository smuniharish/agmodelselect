from decimal import Decimal

import pytest
from pydantic import ValidationError

from agmodelselect import (
    Capability,
    CustomPolicy,
    EffortBounds,
    FreshnessPolicy,
    LLMProfile,
    LLMRequirements,
    ModelEvaluationRequest,
    ModelEvaluationResult,
    ModelRegistrationRequest,
    ModelSelectionRequest,
    ModelUpdateRequest,
    ParameterBounds,
    PricingProfile,
    RegistrySettings,
    SelectableLLM,
    SelectionConstraints,
    SoftPreferences,
    TokenEstimate,
)


def test_llm_profile_and_evidence_round_trip(profile):
    assert LLMProfile.model_validate_json(profile.model_dump_json()) == profile
    assert Capability(id="  Company.Coding  ").id == "company.coding"
    assert (
        PricingProfile(
            currency="usd",
            source="rate-card",
            effective_date="2026-01-01",
            input_token_price=Decimal("0"),
        ).currency
        == "USD"
    )


def test_abc_requires_both_properties():
    class Incomplete(SelectableLLM):
        @property
        def profile(self):
            return LLMProfile(model_id="incomplete", name="Incomplete")

    with pytest.raises(TypeError, match="abstract"):
        Incomplete()  # pyrefly: ignore[bad-instantiation]


@pytest.mark.parametrize(
    ("factory", "values"),
    [
        (LLMProfile, {"model_id": "", "name": "LLM"}),
        (LLMProfile, {"model_id": "llm", "name": " ", "context_window": 1}),
        (
            LLMProfile,
            {"model_id": "llm", "name": "LLM", "context_window": 5, "max_output_tokens": 6},
        ),
        (
            LLMProfile,
            {"model_id": "llm", "name": "LLM", "capabilities": [{"id": "X"}, {"id": "x"}]},
        ),
        (
            LLMProfile,
            {"model_id": "llm", "name": "LLM", "metadata": {"items": [{"api_key": "redacted"}]}},
        ),
        (LLMProfile, {"model_id": "llm", "name": "LLM", "provider": "Open AI"}),
        (LLMProfile, {"model_id": "llm", "name": "LLM", "description": "  "}),
        (LLMProfile, {"model_id": "llm", "name": "LLM", "generation": {"temperature": 2.5}}),
        (LLMProfile, {"model_id": "llm", "name": "LLM", "generation": {"top_p": 1.1}}),
        (LLMProfile, {"model_id": "llm", "name": "LLM", "generation": {"top_k": 0}}),
        (LLMProfile, {"model_id": "llm", "name": "LLM", "generation": {"presence_penalty": -3}}),
        (LLMProfile, {"model_id": "llm", "name": "LLM", "generation": {"seed": 1.5}}),
        (
            LLMProfile,
            {"model_id": "llm", "name": "LLM", "generation": {"reasoning_effort": "huge"}},
        ),
        (
            LLMProfile,
            {
                "model_id": "llm",
                "name": "LLM",
                "version": "v1",
                "benchmarks": [
                    {
                        "benchmark": "mmlu",
                        "score": 0.8,
                        "source": "declared",
                        "observed_at": "2026-01-01T00:00:00Z",
                        "reference": "card",
                        "model_version": "v2",
                    }
                ],
            },
        ),
        (ParameterBounds, {}),
        (ParameterBounds, {"minimum": 1, "maximum": 0.5}),
        (EffortBounds, {}),
        (EffortBounds, {"minimum": "high", "maximum": "low"}),
        (Capability, {"id": "not a capability"}),
        (PricingProfile, {"currency": "US", "source": "rates", "effective_date": "2026-01-01"}),
        (
            PricingProfile,
            {
                "currency": "USD",
                "source": "rates",
                "effective_date": "2026-01-01",
                "output_token_price": -1,
            },
        ),
        (TokenEstimate, {"input_tokens": 2, "output_tokens": 1, "cached_input_tokens": 3}),
        (TokenEstimate, {"input_tokens": True, "output_tokens": 1}),
        (LLMRequirements, {"capabilities": ["Coding"], "preferred_capabilities": ["coding"]}),
        (LLMRequirements, {"required_concurrency": 0}),
        (LLMRequirements, {"required_concurrency": -1}),
        (LLMRequirements, {"required_concurrency": True}),
        (LLMRequirements, {"required_concurrency": 1.5}),
        (FreshnessPolicy, {"max_availability_age": "PT0S"}),
        (FreshnessPolicy, {"max_benchmark_age": "-PT1H"}),
        (FreshnessPolicy, {"max_future_skew": "-PT1S"}),
        (ModelSelectionRequest, {"evaluated_at": "2026-01-01T00:00:00"}),
        (RegistrySettings, {"max_evidence_records": 0}),
        (RegistrySettings, {"max_evidence_records": "10"}),
        (RegistrySettings, {"max_models": 0}),
        (ModelRegistrationRequest, {}),
        (
            ModelUpdateRequest,
            {"profile": {"model_id": "m", "name": "M"}, "lifecycle": "unregistered"},
        ),
        (ModelSelectionRequest, {"weights": SoftPreferences(cost=1)}),
        (ModelSelectionRequest, {"strategy": "weighted"}),
        (ModelSelectionRequest, {"strategy": "weighted", "weights": SoftPreferences()}),
        (ModelSelectionRequest, {"strategy": "capability_first"}),
        (ModelSelectionRequest, {"constraints": SelectionConstraints(min_quality=0.1)}),
    ],
)
def test_invalid_public_contracts(factory, values):
    with pytest.raises(ValidationError) as error:
        factory.model_validate(values)
    assert "redacted" not in str(error.value)


def test_runtime_only_fields_are_not_serialized(runtime, profile):
    model = object()
    request = ModelRegistrationRequest(profile=profile, model=model)
    assert "model" not in request.model_dump()
    registered = runtime.register(request)
    assert registered.model is model
    assert "model" not in registered.model_dump()
    decision = runtime.select(
        ModelSelectionRequest(custom_policy=CustomPolicy(id="ok", check=lambda _: True))
    )
    assert decision.selected is not None
    payload = decision.model_dump()
    assert "model" not in payload["selected"]
    assert payload["custom_policy"] == "ok"


def test_evaluation_result_rejects_inconsistent_eligibility(runtime, profile):
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    result = runtime.evaluate(ModelEvaluationRequest(key=profile.key))
    with pytest.raises(ValidationError, match="must agree"):
        ModelEvaluationResult.model_validate(result.model_dump() | {"eligible": False})
