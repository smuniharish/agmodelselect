from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis.strategies import integers

from agmodelselect import (
    AGModelSelect,
    AGModelSelectError,
    AvailabilityStatus,
    Capability,
    CapabilitySupport,
    CheckStatus,
    ConcurrencyCheck,
    ConcurrencySource,
    CostStatus,
    CustomPolicy,
    DeploymentKind,
    DeploymentLimits,
    EvidenceSource,
    FreshnessPolicy,
    LLMProfile,
    LLMRequirements,
    Metric,
    Modalities,
    ModelDiscoveryRequest,
    ModelEvaluationRequest,
    ModelFilter,
    ModelRegistrationRequest,
    ModelSelectionRequest,
    PerformanceEvidence,
    PerformanceMetric,
    PricingProfile,
    PricingUnit,
    RecordEvidenceRequest,
    RejectionCode,
    SelectionConstraints,
    TokenEstimate,
    UnknownContextPolicy,
)


def _rates(**values):
    return PricingProfile(
        currency=values.pop("currency", "USD"),
        source="rates",
        effective_date=date(2026, 1, 1),
        **values,
    )


@given(inputs=integers(0, 10_000), outputs=integers(0, 10_000), reserve=integers(0, 100))
def test_cost_segments_are_exact_and_margin_is_not_billed(inputs, outputs, reserve):
    runtime = AGModelSelect()
    cached = inputs // 2
    profile = LLMProfile(
        model_id="llm",
        name="LLM",
        context_window=50_000,
        max_output_tokens=10_000,
        pricing=_rates(input_token_price=2, output_token_price=4, cached_input_token_price=1),
    )
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    result = runtime.evaluate(
        ModelEvaluationRequest(
            key=profile.key,
            requirements=LLMRequirements(
                tokens=TokenEstimate(
                    input_tokens=inputs,
                    output_tokens=outputs,
                    cached_input_tokens=cached,
                    reserved_system_tokens=reserve,
                    safety_margin_tokens=1_000,
                )
            ),
        )
    )
    cost = result.evidence.estimated_cost
    assert result.eligible
    assert cost is not None
    assert cost.input_cost == Decimal(2 * (inputs - cached + reserve)) / 1_000_000
    assert cost.cached_input_cost == Decimal(cached) / 1_000_000
    assert cost.output_cost == Decimal(4 * outputs) / 1_000_000
    assert cost.total == cost.input_cost + cost.cached_input_cost + cost.output_cost
    assert result.evidence.context_tokens == inputs + outputs + reserve + 1_000


@pytest.mark.parametrize(
    ("pricing", "tokens", "expected", "code"),
    [
        (None, None, CostStatus.NO_TOKEN_ESTIMATE, RejectionCode.UNKNOWN_METRIC),
        (
            None,
            TokenEstimate(input_tokens=2, output_tokens=0),
            CostStatus.NO_PRICING,
            RejectionCode.UNKNOWN_METRIC,
        ),
        (
            _rates(input_token_price=1),
            TokenEstimate(input_tokens=2, output_tokens=0, cached_input_tokens=1),
            CostStatus.MISSING_RATE,
            RejectionCode.UNKNOWN_METRIC,
        ),
        (
            _rates(currency="EUR", input_token_price=1),
            TokenEstimate(input_tokens=2, output_tokens=0),
            CostStatus.CURRENCY_MISMATCH,
            RejectionCode.CURRENCY,
        ),
        (
            _rates(input_token_price=2, unit=PricingUnit.PER_TOKEN),
            TokenEstimate(input_tokens=2, output_tokens=0),
            CostStatus.KNOWN,
            RejectionCode.METRIC_LIMIT,
        ),
    ],
)
def test_unpriced_or_incompatible_models_cannot_pass_hard_budget(
    runtime, pricing, tokens, expected, code
):
    profile = LLMProfile(model_id="llm", name="LLM", pricing=pricing, context_window=100)
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    request = ModelEvaluationRequest(
        key=profile.key,
        requirements=LLMRequirements(tokens=tokens),
        constraints=SelectionConstraints(max_estimated_cost=Decimal(3)),
    )
    result = runtime.evaluate(request)
    assert not result.eligible
    assert result.rejections[0].code == code
    assert result.evidence.cost_status == expected
    if expected == CostStatus.KNOWN:
        assert result.evidence.estimated_cost is not None
        assert result.evidence.estimated_cost.total == Decimal(4)
    else:
        assert result.evidence.estimated_cost is None
        assert Metric.COST in result.evidence.unknown_metrics


@pytest.mark.parametrize(
    ("context", "output", "unknown", "checks", "eligible"),
    [
        (100, 25, UnknownContextPolicy.REJECT, [CheckStatus.PASSED, CheckStatus.PASSED], True),
        (99, 24, UnknownContextPolicy.ALLOW, [CheckStatus.REJECTED, CheckStatus.REJECTED], False),
        (
            None,
            24,
            UnknownContextPolicy.ALLOW,
            [CheckStatus.UNKNOWN_ALLOWED, CheckStatus.REJECTED],
            False,
        ),
        (
            None,
            None,
            UnknownContextPolicy.REJECT,
            [CheckStatus.REJECTED, CheckStatus.REJECTED],
            False,
        ),
        (
            100,
            None,
            UnknownContextPolicy.ALLOW,
            [CheckStatus.PASSED, CheckStatus.UNKNOWN_ALLOWED],
            True,
        ),
    ],
)
def test_context_and_output_budgets_are_independent(
    runtime, context, output, unknown, checks, eligible
):
    profile = LLMProfile(
        model_id="llm", name="LLM", context_window=context, max_output_tokens=output
    )
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    result = runtime.evaluate(
        ModelEvaluationRequest(
            key=profile.key,
            requirements=LLMRequirements(
                minimum_context_window=100,
                tokens=TokenEstimate(
                    input_tokens=60,
                    output_tokens=25,
                    reserved_system_tokens=10,
                    safety_margin_tokens=5,
                ),
            ),
            constraints=SelectionConstraints(unknown_context=unknown),
        )
    )
    assert result.eligible is eligible
    assert [item.status for item in result.checks[-2:]] == checks
    assert result.evidence.context_tokens == 100


def test_capability_matching_modality_and_discovery(runtime):
    profile = LLMProfile(
        model_id="llm",
        name="LLM",
        modalities=Modalities(inputs={"text"}, outputs={"text"}),
        groups={"prod"},
        capabilities=(
            Capability(id="team.reasoning"),
            Capability(id="coding", support=CapabilitySupport.INFERRED),
            Capability(id="audio_input", support=CapabilitySupport.UNSUPPORTED),
        ),
    )
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    options = {
        "filters": ModelFilter(groups={"prod"}),
        "requirements": LLMRequirements(
            capabilities={"TEAM.REASONING", "coding", "audio_input", "tool_calling"},
            modalities=Modalities(inputs={"image"}),
        ),
    }
    result = runtime.evaluate(ModelEvaluationRequest.model_validate(options | {"key": profile.key}))
    assert [item.field for item in result.rejections] == [
        "capabilities.audio_input",
        "capabilities.coding",
        "capabilities.tool_calling",
        "modalities",
    ]
    assert {item.id: item.support for item in result.evidence.capabilities} == {
        "audio_input": CapabilitySupport.UNSUPPORTED,
        "coding": CapabilitySupport.INFERRED,
        "tool_calling": CapabilitySupport.UNKNOWN,
        "team.reasoning": CapabilitySupport.DECLARED,
    }
    assert runtime.discover(ModelDiscoveryRequest.model_validate(options)).total == 0
    eligible = runtime.discover(
        ModelDiscoveryRequest(
            filters=options["filters"],
            requirements=LLMRequirements(
                capabilities={"team.reasoning", "coding"},
                allow_inferred_capabilities=True,
                modalities=Modalities(inputs={"text"}),
            ),
        )
    )
    assert eligible.matches[0].key == profile.key


def test_governance_checks_and_explicit_custom_policy(runtime):
    profile = LLMProfile(
        model_id="llm",
        name="LLM",
        version="v1",
        availability=AvailabilityStatus.AVAILABLE,
        metadata={"provider": "private-provider"},
        limits=DeploymentLimits(
            location="local-eu",
            deployment_kind=DeploymentKind.LOCAL,
            allowed_data_classifications={"internal"},
        ),
    )
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    denied = runtime.evaluate(
        ModelEvaluationRequest(
            key=profile.key,
            filters=ModelFilter(tags={"approved"}),
            requirements=LLMRequirements(data_classification="restricted"),
            constraints=SelectionConstraints(
                require_available=True,
                allowed_model_ids={"other"},
                denied_model_ids={"llm"},
                approved_versions={"v2"},
                required_location="local-us",
                local_or_on_premises=True,
                allowed_data_classifications={"public"},
            ),
        )
    )
    assert [reason.field for reason in denied.rejections] == [
        "tags",
        "allowed_model_ids",
        "denied_model_ids",
        "approved_versions",
        "allowed_data_classifications",
        "deployment_data_classification",
        "required_location",
    ]

    def reject_vendor(request):
        assert not hasattr(request, "model")
        allowed = request.profile.metadata.pop("provider") != "private-provider"
        return allowed

    policy = CustomPolicy(id="approved_vendor", check=reject_vendor)
    options = ModelEvaluationRequest(key=profile.key, custom_policy=policy)
    for _ in range(2):
        result = runtime.evaluate(options)
        assert result.rejections[0].code == RejectionCode.CUSTOM_POLICY
        assert result.rejections[0].field == "policy.approved_vendor"
        assert "private-provider" not in result.model_dump_json()
    invalid = CustomPolicy.model_validate({"id": "invalid", "check": lambda _: "invalid"})
    with pytest.raises(AGModelSelectError, match="must return a boolean"):
        runtime.evaluate(ModelEvaluationRequest(key=profile.key, custom_policy=invalid))


def _concurrency_request(key, required, **constraints):
    return ModelEvaluationRequest(
        key=key,
        requirements=LLMRequirements(required_concurrency=required),
        constraints=SelectionConstraints(**constraints),
        evaluated_at=datetime(2026, 1, 2, tzinfo=UTC),
    )


def _capacity(value, source="measured", observed_at=datetime(2026, 1, 1, tzinfo=UTC)):
    return PerformanceEvidence(
        metric=PerformanceMetric.CONCURRENCY_LIMIT,
        value=value,
        source=source,
        observed_at=observed_at,
        reference="capacity-plan",
    )


@pytest.mark.parametrize(
    ("capacity", "required", "status", "code"),
    [
        (10, 4, CheckStatus.PASSED, None),
        (4, 4, CheckStatus.PASSED, None),
        (3, 4, CheckStatus.REJECTED, RejectionCode.METRIC_LIMIT),
        (None, 4, CheckStatus.REJECTED, RejectionCode.UNKNOWN_METRIC),
    ],
)
def test_required_concurrency_against_deployment_capacity(
    runtime, capacity, required, status, code
):
    profile = LLMProfile(
        model_id="llm", name="LLM", limits=DeploymentLimits(max_concurrency=capacity)
    )
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    result = runtime.evaluate(_concurrency_request(profile.key, required))
    check = result.evidence.concurrency
    assert check == ConcurrencyCheck(
        required=required,
        capacity=capacity,
        source=ConcurrencySource.UNKNOWN
        if capacity is None
        else ConcurrencySource.DEPLOYMENT_LIMIT,
        status=status,
    )
    assert result.eligible is (code is None)
    assert [(item.code, item.field) for item in result.rejections] == (
        [] if code is None else [(code, "required_concurrency")]
    )
    assert runtime.evaluate(ModelEvaluationRequest(key=profile.key)).evidence.concurrency is None


def test_concurrency_from_admitted_evidence_and_deployment_precedence(runtime):
    evidence_only = LLMProfile(model_id="evidence", name="Evidence")
    limited = LLMProfile(
        model_id="limited",
        name="Limited",
        limits=DeploymentLimits(max_concurrency=2),
        performance=(_capacity(100),),
    )
    for profile in evidence_only, limited:
        runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    runtime.record_evidence(RecordEvidenceRequest(key=evidence_only.key, evidence=_capacity(8)))

    derived = runtime.evaluate(_concurrency_request(evidence_only.key, 8))
    assert derived.eligible
    assert derived.evidence.concurrency is not None
    assert derived.evidence.concurrency.source == ConcurrencySource.PERFORMANCE_EVIDENCE
    assert derived.evidence.concurrency.capacity == 8
    assert not runtime.evaluate(_concurrency_request(evidence_only.key, 9)).eligible

    excluded = runtime.evaluate(
        _concurrency_request(evidence_only.key, 1, metric_sources={EvidenceSource.DECLARED})
    )
    assert excluded.rejections[0].code == RejectionCode.UNKNOWN_METRIC
    stale = runtime.evaluate(
        _concurrency_request(
            evidence_only.key, 1, freshness=FreshnessPolicy(max_performance_age=timedelta(hours=1))
        )
    )
    assert stale.evidence.concurrency is not None
    assert stale.evidence.concurrency.source == ConcurrencySource.UNKNOWN
    assert [(item.code, item.field) for item in stale.rejections] == [
        (RejectionCode.STALE_EVIDENCE, "required_concurrency")
    ]

    overridden = runtime.evaluate(_concurrency_request(limited.key, 4))
    assert overridden.evidence.concurrency is not None
    assert overridden.evidence.concurrency.source == ConcurrencySource.DEPLOYMENT_LIMIT
    assert overridden.evidence.concurrency.capacity == 2
    assert overridden.rejections[0].code == RejectionCode.METRIC_LIMIT


def test_discovery_and_selection_respect_concurrency_deterministically(runtime):
    for model_id, capacity in (("small", 2), ("large", 8), ("unknown", None), ("exact", 4)):
        profile = LLMProfile(
            model_id=model_id, name=model_id, limits=DeploymentLimits(max_concurrency=capacity)
        )
        runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    requirements = LLMRequirements(required_concurrency=4)
    found = runtime.discover(ModelDiscoveryRequest(requirements=requirements))
    assert [item.key.id for item in found.matches] == ["exact", "large"]
    request = ModelSelectionRequest(
        requirements=requirements, evaluated_at=datetime(2026, 1, 2, tzinfo=UTC)
    )
    decision = runtime.select(request)
    assert decision.selected is not None
    assert decision.selected.key.id == "exact"
    assert {row.key.id: row.rejections[0].code for row in decision.rejected} == {
        "small": RejectionCode.METRIC_LIMIT,
        "unknown": RejectionCode.UNKNOWN_METRIC,
    }
    assert runtime.select(request).model_dump_json() == decision.model_dump_json()
