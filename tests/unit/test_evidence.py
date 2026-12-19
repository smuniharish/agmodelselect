from datetime import timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from agmodelselect import (
    AGModelSelectError,
    AvailabilityEvidence,
    AvailabilityStatus,
    BenchmarkEvidence,
    EvidenceSource,
    FeedbackEvidence,
    LLMProfile,
    LLMRequirements,
    Metric,
    ModelEvaluationRequest,
    ModelGetRequest,
    ModelRegistrationRequest,
    PerformanceEvidence,
    RecordEvidenceRequest,
    RefreshRequest,
    SelectionConstraints,
    TelemetryEvidence,
)


def test_evidence_refresh_appends_and_version_mismatch_is_atomic(runtime, observed):
    profile = LLMProfile(model_id="llm", name="LLM", version="v1")
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    observation = TelemetryEvidence(
        observed_at=observed,
        reference="app",
        input_tokens=0,
        output_tokens=15,
        actual_cost=Decimal("0.001"),
        currency="USD",
        latency_ms=51,
        time_to_first_token_ms=10,
        metadata={"trace": ["external"]},
    )
    feedback = FeedbackEvidence(
        observed_at=observed, reference="app", rating=0.8, outcome="accepted"
    )
    availability = AvailabilityEvidence(observed_at=observed, reference="ops", status="available")
    mismatch = BenchmarkEvidence(
        benchmark="eval",
        task="coding",
        observed_at=observed,
        reference="suite",
        score=0.5,
        model_version="v2",
        source=EvidenceSource.MEASURED,
    )
    receipt = runtime.record_evidence(RecordEvidenceRequest(key=profile.key, evidence=observation))
    assert (receipt.appended, receipt.total) == (1, 1)
    with pytest.raises(AGModelSelectError, match="version"):
        runtime.refresh(RefreshRequest(key=profile.key, evidence=(feedback, mismatch)))
    assert runtime.get(ModelGetRequest(key=profile.key)).evidence == (observation,)
    receipt = runtime.refresh(RefreshRequest(key=profile.key, evidence=(feedback, availability)))
    assert (receipt.appended, receipt.total) == (2, 3)
    observation.metadata.clear()
    rows = runtime.get(ModelGetRequest(key=profile.key)).evidence
    assert [item.kind for item in rows] == ["telemetry", "feedback", "availability"]
    assert rows[0].metadata == {"trace": ["external"]}
    rows[0].metadata.clear()
    assert runtime.get(ModelGetRequest(key=profile.key)).evidence[0].metadata == {
        "trace": ["external"]
    }
    result = runtime.evaluate(
        ModelEvaluationRequest(
            key=profile.key, constraints=SelectionConstraints(require_available=True)
        )
    )
    assert result.eligible
    assert result.evidence.availability_evidence == availability
    assert {Metric.COST, Metric.LATENCY, Metric.QUALITY} <= result.evidence.unknown_metrics


def test_quality_requires_matching_task_and_benchmark_and_preserves_provenance(
    runtime, profile, observed
):
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    example = {
        "benchmark": "coding-suite",
        "task": "coding",
        "observed_at": observed,
        "reference": "lab",
        "score": 75,
        "scale_min": 50,
        "scale_max": 100,
        "source": EvidenceSource.MEASURED,
        "sample_size": 400,
        "metadata": {"private_notes": "not for decision output"},
    }
    benchmark = BenchmarkEvidence.model_validate(example)
    runtime.refresh(
        RefreshRequest(
            key=profile.key,
            evidence=(
                benchmark,
                BenchmarkEvidence.model_validate(example | {"task": "reasoning", "score": 100}),
                BenchmarkEvidence.model_validate(
                    example | {"benchmark": "different", "score": 100}
                ),
                BenchmarkEvidence.model_validate(
                    example
                    | {
                        "source": EvidenceSource.ESTIMATED,
                        "score": 100,
                        "observed_at": observed + timedelta(days=1),
                    }
                ),
            ),
        )
    )
    result = runtime.evaluate(
        ModelEvaluationRequest(
            key=profile.key,
            task="coding",
            requirements=LLMRequirements(benchmark="coding-suite"),
            constraints=SelectionConstraints(min_quality=0.6),
        )
    )
    assert not result.eligible
    used = result.evidence.benchmark
    assert used is not None
    assert used.normalized_score == 0.5
    assert used.source == EvidenceSource.MEASURED
    assert used.reference == "lab"
    assert used.sample_size == 400
    assert "private_notes" not in result.model_dump_json()


def test_performance_scope_provenance_source_restrictions_and_availability(runtime, observed):
    samples = {"metric": "p95_latency_ms", "observed_at": observed, "reference": "loadtest"}
    profile = LLMProfile(
        model_id="llm",
        name="LLM",
        availability=AvailabilityStatus.AVAILABLE,
        performance=(
            PerformanceEvidence.model_validate(samples | {"source": "measured", "value": 20}),
            PerformanceEvidence.model_validate(
                samples | {"metric": "tokens_per_second", "source": "unknown"}
            ),
        ),
    )
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    scoped = PerformanceEvidence.model_validate(
        samples | {"source": "estimated", "task": "coding", "value": 70}
    )
    runtime.refresh(
        RefreshRequest(
            key=profile.key,
            evidence=(
                AvailabilityEvidence(observed_at=observed, reference="ops", status="unavailable"),
                AvailabilityEvidence(
                    observed_at=observed - timedelta(days=1), reference="ops", status="available"
                ),
                scoped,
                PerformanceEvidence.model_validate(
                    samples | {"source": "declared", "task": "coding", "value": 500}
                ),
                PerformanceEvidence.model_validate(
                    samples | {"source": "measured", "task": "reasoning", "value": 500}
                ),
            ),
        )
    )
    result = runtime.evaluate(
        ModelEvaluationRequest(
            key=profile.key, task="coding", constraints=SelectionConstraints(max_latency_ms=50)
        )
    )
    assert [r.field for r in result.rejections] == ["availability", "max_latency_ms"]
    assert scoped in result.evidence.performance
    assert Metric.THROUGHPUT in result.evidence.unknown_metrics
    measured = runtime.evaluate(
        ModelEvaluationRequest(
            key=profile.key,
            task="coding",
            constraints=SelectionConstraints(
                max_latency_ms=50, metric_sources={EvidenceSource.MEASURED}
            ),
        )
    )
    assert [r.field for r in measured.rejections] == ["availability"]
    assert measured.evidence.performance[0].value == 20


@pytest.mark.parametrize(
    ("factory", "extra"),
    [
        (PerformanceEvidence, {"metric": "p50_latency_ms", "source": "unknown", "value": 1}),
        (PerformanceEvidence, {"metric": "p50_latency_ms", "source": "measured"}),
        (PerformanceEvidence, {"metric": "concurrency_limit", "source": "declared", "value": 1.5}),
        (BenchmarkEvidence, {"score": 3, "task": "coding", "benchmark": "b", "source": "measured"}),
        (
            BenchmarkEvidence,
            {"score": 1, "scale_min": 1, "task": "t", "benchmark": "b", "source": "declared"},
        ),
        (TelemetryEvidence, {"actual_cost": "0.001"}),
        (TelemetryEvidence, {}),
        (FeedbackEvidence, {}),
        (AvailabilityEvidence, {"status": "available", "observed_at": "2026-01-01T00:00:00"}),
    ],
)
def test_invalid_external_evidence(factory, extra, observed):
    with pytest.raises(ValidationError):
        factory.model_validate({"observed_at": observed, "reference": "source"} | extra)
