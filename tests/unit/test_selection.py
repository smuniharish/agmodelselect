from datetime import date
from decimal import Decimal

import pytest

from agmodelselect import (
    AGModelSelectError,
    BenchmarkEvidence,
    Capability,
    ErrorCode,
    EvidenceSource,
    Lifecycle,
    LLMProfile,
    LLMRequirements,
    Metric,
    MissingMetricPolicy,
    ModelRegistrationRequest,
    ModelSelectionRequest,
    ModelUpdateRequest,
    PerformanceEvidence,
    PerformanceMetric,
    PricingProfile,
    RecordEvidenceRequest,
    RejectionCode,
    SelectionConstraints,
    SoftPreferences,
    Strategy,
    TokenEstimate,
)


@pytest.mark.parametrize(
    ("strategy", "weights", "winner"),
    [
        (Strategy.QUALITY_FIRST, None, "quality"),
        (Strategy.COST_FIRST, None, "budget"),
        (Strategy.LATENCY_FIRST, None, "fast"),
        (Strategy.BALANCED, None, "budget"),
        (Strategy.CAPABILITY_FIRST, None, "fast"),
        (Strategy.WEIGHTED, SoftPreferences(context=1, throughput=1), "fast"),
    ],
)
def test_strategies_rank_only_eligible_deployments(runtime, observed, strategy, weights, winner):
    models = {}
    for key, price, latency, quality, context, throughput in (
        ("quality", 10, 100, 9, 20_000, 10),
        ("budget", 1, 50, 7, 10_000, 20),
        ("fast", 5, 10, 1, 30_000, 100),
        ("over_budget", 100, 1, 10, 100_000, 1_000),
    ):
        model = models[key] = object()
        profile = LLMProfile(
            model_id=key,
            name=key,
            context_window=context,
            max_output_tokens=1_000,
            capabilities=(Capability(id="coding"), Capability(id="structured_output"))
            if key == "fast"
            else (Capability(id="coding"),),
            pricing=PricingProfile(
                currency="USD",
                input_token_price=price,
                output_token_price=price,
                source="rates",
                effective_date=date(2026, 1, 1),
            ),
            performance=(
                PerformanceEvidence(
                    metric=PerformanceMetric.P95_LATENCY_MS,
                    source=EvidenceSource.MEASURED,
                    observed_at=observed,
                    reference="test",
                    value=latency,
                ),
                PerformanceEvidence(
                    metric=PerformanceMetric.TOKENS_PER_SECOND,
                    source=EvidenceSource.MEASURED,
                    observed_at=observed,
                    reference="test",
                    value=throughput,
                ),
            ),
        )
        runtime.register(ModelRegistrationRequest(profile=profile, model=model))
        runtime.record_evidence(
            RecordEvidenceRequest(
                key=profile.key,
                evidence=BenchmarkEvidence(
                    benchmark="suite",
                    task="coding",
                    score=quality,
                    scale_max=10,
                    observed_at=observed,
                    reference="test",
                    source=EvidenceSource.MEASURED,
                ),
            )
        )
    decision = runtime.select(
        ModelSelectionRequest(
            strategy=strategy,
            weights=weights,
            task="coding",
            requirements=LLMRequirements(
                capabilities={"coding"},
                preferred_capabilities={"structured_output"},
                benchmark="suite",
                tokens=TokenEstimate(input_tokens=2_000, output_tokens=1_000),
            ),
            constraints=SelectionConstraints(
                max_estimated_cost=Decimal("0.03"), max_latency_ms=100
            ),
        )
    )
    assert decision.selected is not None
    assert decision.selected.model is models[winner]
    assert decision.selected.contributions
    assert decision.strategy == strategy
    assert [row.rank for row in decision.alternatives] == [2, 3]
    assert decision.alternatives[0].explanation
    assert decision.rejected[0].key.id == "over_budget"
    assert decision.rejected[0].rejections[0].field == "max_estimated_cost"


def test_missing_metrics_policies_do_not_treat_missing_observations_as_zero(runtime, observed):
    for name in ("b", "a"):
        evidence = PerformanceEvidence(
            metric=PerformanceMetric.P95_LATENCY_MS,
            source=EvidenceSource.MEASURED,
            observed_at=observed,
            reference="source",
            value=20,
        )
        profile = LLMProfile(
            model_id=name,
            name=name,
            context_window=5 if name == "b" else 10,
            performance=(evidence,) if name == "b" else (),
        )
        runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    options = {"strategy": Strategy.WEIGHTED, "weights": SoftPreferences(context=2, latency=1)}
    last = runtime.select(ModelSelectionRequest(**options))
    assert last.selected is not None
    assert last.selected.key.id == "b"
    assert last.alternatives[0].score == 1
    assert "Less weighted evidence" in last.alternatives[0].explanation
    ignored = runtime.select(
        ModelSelectionRequest(missing_metrics=MissingMetricPolicy.IGNORE, **options)
    )
    assert ignored.selected is not None
    assert ignored.selected.key.id == "a"
    rejected = runtime.select(
        ModelSelectionRequest(missing_metrics=MissingMetricPolicy.REJECT, **options)
    )
    assert rejected.selected is not None
    assert rejected.selected.key.id == "b"
    assert rejected.rejected[0].rejections[0].field == Metric.LATENCY


@pytest.mark.parametrize("deployments", [("east", "west"), ("west", "east")])
def test_ties_use_deployment_key_and_no_selection_is_explicit(runtime, deployments):
    for deployment in deployments:
        profile = LLMProfile(model_id="llm", name="LLM", version="v1", deployment=deployment)
        runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    selection = runtime.select(ModelSelectionRequest())
    assert selection.selected is not None
    assert selection.selected.score is None
    assert selection.selected.key.deployment == "east"
    assert selection.selected.evaluation.checks[1].status == "unknown_allowed"
    assert "Tied" in selection.alternatives[0].explanation
    unavailable = runtime.select(
        ModelSelectionRequest(constraints=SelectionConstraints(require_available=True))
    )
    assert unavailable.selected is None
    assert not unavailable.alternatives
    assert all(r.rejections[0].code == RejectionCode.UNAVAILABLE for r in unavailable.rejected)
    with pytest.raises(AGModelSelectError) as error:
        runtime.select(ModelSelectionRequest(candidate_limit=1))
    assert error.value.info.code == ErrorCode.LIMIT_EXCEEDED


def test_disabled_and_missing_benchmark_are_rejected(runtime, profile):
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    decisions = runtime.select(
        ModelSelectionRequest(
            task="coding",
            requirements=LLMRequirements(benchmark="absent"),
            constraints=SelectionConstraints(min_quality=0.1),
        )
    )
    assert decisions.selected is None
    assert decisions.rejected[0].rejections[0].field == "min_quality"
    runtime.update(ModelUpdateRequest(profile=profile, lifecycle=Lifecycle.DISABLED))
    assert runtime.select(ModelSelectionRequest()).rejected[0].rejections[0].field == "lifecycle"


def test_cost_first_distinguishes_close_quotes_despite_an_expensive_outlier(runtime):
    for model_id, price in (("a", "1.000000000001"), ("b", "1"), ("c", "10000000")):
        profile = LLMProfile(
            model_id=model_id,
            name=model_id,
            context_window=2,
            pricing=PricingProfile(
                currency="USD",
                input_token_price=Decimal(price),
                source="rates",
                effective_date=date(2026, 1, 1),
            ),
        )
        runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    result = runtime.select(
        ModelSelectionRequest(
            strategy=Strategy.COST_FIRST,
            requirements=LLMRequirements(tokens=TokenEstimate(input_tokens=1, output_tokens=0)),
        )
    )
    assert result.selected is not None
    assert result.selected.key.id == "b"
    assert result.alternatives[0].key.id == "a"
    assert result.alternatives[0].explanation.startswith("Lower weighted")
