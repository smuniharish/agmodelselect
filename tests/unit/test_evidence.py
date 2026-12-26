from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from agmodelselect import (
    AGModelSelectError,
    AvailabilityEvidence,
    AvailabilityStatus,
    BenchmarkEvidence,
    EvidenceSource,
    FreshnessPolicy,
    FreshnessStatus,
    LLMProfile,
    LLMRequirements,
    Metric,
    MissingMetricPolicy,
    ModelDiscoveryRequest,
    ModelEvaluationRequest,
    ModelGetRequest,
    ModelRegistrationRequest,
    ModelSelectionRequest,
    ModelUpdateRequest,
    PerformanceEvidence,
    RecordEvidenceRequest,
    RefreshRequest,
    RejectionCode,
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
        runtime.refresh(RefreshRequest(key=profile.key, evidence=(availability, mismatch)))
    assert runtime.get(ModelGetRequest(key=profile.key)).evidence == (observation,)
    receipt = runtime.refresh(RefreshRequest(key=profile.key, evidence=(availability,)))
    assert (receipt.appended, receipt.total) == (1, 2)
    observation.metadata.clear()
    rows = runtime.get(ModelGetRequest(key=profile.key)).evidence
    assert [item.kind for item in rows] == ["telemetry", "availability"]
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
        (AvailabilityEvidence, {"status": "available", "observed_at": "2026-01-01T00:00:00"}),
    ],
)
def test_invalid_external_evidence(factory, extra, observed):
    with pytest.raises(ValidationError):
        factory.model_validate({"observed_at": observed, "reference": "source"} | extra)


NOW = datetime(2026, 1, 2, tzinfo=UTC)
HOUR = timedelta(hours=1)


def _availability(at, status="available"):
    return AvailabilityEvidence(observed_at=at, reference="ops", status=status)


def _latency(at, value, source="measured"):
    return PerformanceEvidence(
        metric="p95_latency_ms", value=value, source=source, observed_at=at, reference="load"
    )


def _evaluate(runtime, key, *, at=NOW, task=None, requirements=None, **constraints):
    return runtime.evaluate(
        ModelEvaluationRequest(
            key=key,
            task=task,
            requirements=requirements or LLMRequirements(),
            constraints=SelectionConstraints(**constraints),
            evaluated_at=at,
        )
    )


def _freshness(result, field):
    return next(item for item in result.evidence.freshness if item.field == field)


@pytest.mark.parametrize(
    ("age", "status", "availability", "check", "code"),
    [
        (HOUR - timedelta(seconds=1), FreshnessStatus.FRESH, "available", "passed", None),
        (HOUR, FreshnessStatus.FRESH, "available", "passed", None),
        (
            HOUR + timedelta(microseconds=1),
            FreshnessStatus.STALE,
            "unknown",
            "rejected",
            RejectionCode.STALE_EVIDENCE,
        ),
    ],
)
def test_availability_age_boundary_and_hard_requirement(
    runtime, profile, age, status, availability, check, code
):
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    observed = _availability(NOW - age)
    runtime.record_evidence(RecordEvidenceRequest(key=profile.key, evidence=observed))
    policy = FreshnessPolicy(max_availability_age=HOUR)
    result = _evaluate(runtime, profile.key, require_available=True, freshness=policy)
    fresh = _freshness(result, "availability")
    assert (fresh.status, fresh.observed_at, fresh.age, fresh.max_age) == (
        status,
        observed.observed_at,
        age,
        HOUR,
    )
    assert result.evidence.availability == availability
    assert result.evidence.availability_evidence == (observed if code is None else None)
    assert [item.status for item in result.checks if item.field == "availability"] == [check]
    assert [item.code for item in result.rejections] == ([code] if code else [])
    soft = _evaluate(runtime, profile.key, freshness=policy)
    assert soft.eligible
    assert soft.checks[1].status == ("passed" if code is None else "unknown_allowed")


def test_stale_negative_observation_is_not_current_and_newest_stale_is_reported(runtime, profile):
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    newest = _availability(NOW - 2 * HOUR, "unavailable")
    oldest = _availability(NOW - 3 * HOUR, "available")
    runtime.refresh(RefreshRequest(key=profile.key, evidence=(newest, oldest)))
    policy = FreshnessPolicy(max_availability_age=HOUR)
    result = _evaluate(runtime, profile.key, freshness=policy)
    assert result.evidence.availability == AvailabilityStatus.UNKNOWN
    assert _freshness(result, "availability").observed_at == newest.observed_at
    assert _evaluate(runtime, profile.key).evidence.availability == AvailabilityStatus.UNAVAILABLE


@pytest.mark.parametrize(
    ("declared", "max_age", "expected"),
    [
        (AvailabilityStatus.AVAILABLE, None, AvailabilityStatus.AVAILABLE),
        (AvailabilityStatus.AVAILABLE, HOUR, AvailabilityStatus.UNKNOWN),
        (AvailabilityStatus.DEGRADED, HOUR, AvailabilityStatus.UNKNOWN),
        (AvailabilityStatus.UNAVAILABLE, HOUR, AvailabilityStatus.UNAVAILABLE),
    ],
)
def test_missing_availability_evidence_and_undated_declarations(
    runtime, declared, max_age, expected
):
    profile = LLMProfile(model_id="llm", name="LLM", availability=declared)
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    policy = FreshnessPolicy(max_availability_age=max_age)
    result = _evaluate(runtime, profile.key, require_available=True, freshness=policy)
    fresh = _freshness(result, "availability")
    assert (fresh.status, fresh.observed_at, fresh.age) == (FreshnessStatus.MISSING, None, None)
    assert result.evidence.availability == expected
    assert result.eligible is (expected == AvailabilityStatus.AVAILABLE)
    if not result.eligible:
        assert result.rejections[0].code == RejectionCode.UNAVAILABLE


def test_future_dated_evidence_is_ignored_unless_within_allowed_skew(runtime, profile):
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    future = _availability(NOW + HOUR)
    runtime.record_evidence(RecordEvidenceRequest(key=profile.key, evidence=future))
    result = _evaluate(runtime, profile.key, require_available=True)
    fresh = _freshness(result, "availability")
    assert (fresh.status, fresh.age) == (FreshnessStatus.FUTURE, -HOUR)
    assert result.evidence.availability_evidence is None
    assert result.rejections[0].code == RejectionCode.FUTURE_EVIDENCE
    skewed = _evaluate(
        runtime,
        profile.key,
        require_available=True,
        freshness=FreshnessPolicy(max_future_skew=HOUR),
    )
    assert skewed.eligible
    assert _freshness(skewed, "availability").status == FreshnessStatus.FRESH

    current = _availability(NOW - HOUR, "degraded")
    runtime.record_evidence(RecordEvidenceRequest(key=profile.key, evidence=current))
    result = _evaluate(runtime, profile.key)
    assert result.evidence.availability_evidence == current
    assert _freshness(result, "availability").status == FreshnessStatus.FRESH


def test_newer_evidence_wins_regardless_of_ingestion_order(runtime, profile):
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    newer, older = _availability(NOW - HOUR, "unavailable"), _availability(NOW - 2 * HOUR)
    for item in newer, older:
        runtime.record_evidence(RecordEvidenceRequest(key=profile.key, evidence=item))
    assert _evaluate(runtime, profile.key).evidence.availability_evidence == newer
    assert runtime.get(ModelGetRequest(key=profile.key)).evidence == (older, newer)


def test_independent_thresholds_and_stale_metrics_become_unknown(runtime, profile):
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    at = NOW - 2 * HOUR
    benchmark = BenchmarkEvidence(
        benchmark="suite",
        task="coding",
        score=0.9,
        source=EvidenceSource.MEASURED,
        observed_at=at,
        reference="lab",
    )
    runtime.refresh(
        RefreshRequest(key=profile.key, evidence=(_availability(at), _latency(at, 20), benchmark))
    )
    requirements = LLMRequirements(benchmark="suite")
    options = {
        "task": "coding",
        "requirements": requirements,
        "require_available": True,
        "max_latency_ms": 50,
        "min_quality": 0.5,
    }
    mixed = FreshnessPolicy(
        max_availability_age=3 * HOUR, max_performance_age=HOUR, max_benchmark_age=24 * HOUR
    )
    result = _evaluate(runtime, profile.key, freshness=mixed, **options)
    assert [(item.field, item.status) for item in result.evidence.freshness] == [
        ("availability", FreshnessStatus.FRESH),
        ("performance.p95_latency_ms", FreshnessStatus.STALE),
        ("benchmark.suite", FreshnessStatus.FRESH),
    ]
    assert [(item.code, item.field) for item in result.rejections] == [
        (RejectionCode.STALE_EVIDENCE, "max_latency_ms")
    ]
    assert result.evidence.performance == ()
    assert Metric.LATENCY in result.evidence.unknown_metrics
    assert Metric.QUALITY not in result.evidence.unknown_metrics

    expired = FreshnessPolicy(max_benchmark_age=HOUR)
    stale_quality = _evaluate(runtime, profile.key, freshness=expired, **options)
    assert [(item.code, item.field) for item in stale_quality.rejections] == [
        (RejectionCode.STALE_EVIDENCE, "min_quality")
    ]
    assert stale_quality.evidence.benchmark is None
    assert Metric.QUALITY in stale_quality.evidence.unknown_metrics

    missing = _evaluate(
        runtime, profile.key, **options | {"requirements": LLMRequirements(benchmark="other")}
    )
    assert _freshness(missing, "benchmark.other").status == FreshnessStatus.MISSING
    assert missing.rejections[0].code == RejectionCode.UNKNOWN_METRIC


def test_fresh_lower_priority_evidence_replaces_stale_measurement(runtime, profile):
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    stale = _latency(NOW - 2 * HOUR, 10)
    declared = _latency(NOW - timedelta(minutes=5), 40, source="declared")
    runtime.refresh(RefreshRequest(key=profile.key, evidence=(stale, declared)))
    policy = FreshnessPolicy(max_performance_age=HOUR)
    assert _evaluate(runtime, profile.key).evidence.performance == (stale,)
    result = _evaluate(runtime, profile.key, freshness=policy)
    assert result.evidence.performance == (declared,)
    assert _freshness(result, "performance.p95_latency_ms").status == FreshnessStatus.FRESH


def test_selection_applies_freshness_with_explanations(runtime):
    for model_id, age in (("current", timedelta(minutes=5)), ("expired", 2 * HOUR)):
        profile = LLMProfile(model_id=model_id, name=model_id)
        runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
        runtime.refresh(
            RefreshRequest(
                key=profile.key, evidence=(_availability(NOW - age), _latency(NOW - age, 10))
            )
        )
    policy = SelectionConstraints(
        require_available=True,
        freshness=FreshnessPolicy(max_availability_age=HOUR, max_performance_age=HOUR),
    )
    request = ModelSelectionRequest(strategy="latency_first", constraints=policy, evaluated_at=NOW)
    decision = runtime.select(request)
    assert decision.evaluated_at == NOW
    assert decision.selected is not None
    assert decision.selected.key.id == "current"
    assert decision.selected.evaluation.evaluated_at == NOW
    assert [(item.code, item.field) for item in decision.rejected[0].rejections] == [
        (RejectionCode.STALE_EVIDENCE, "availability")
    ]
    discovered = runtime.discover(ModelDiscoveryRequest(constraints=policy, evaluated_at=NOW))
    assert [item.key.id for item in discovered.matches] == ["current"]
    assert runtime.select(request).model_dump_json() == decision.model_dump_json()

    unknown_latency = ModelSelectionRequest(
        strategy="latency_first",
        missing_metrics="reject",
        constraints=SelectionConstraints(freshness=policy.freshness),
        evaluated_at=NOW,
    )
    rejected = runtime.select(unknown_latency).rejected
    assert [(row.key.id, row.rejections[0].code) for row in rejected] == [
        ("expired", RejectionCode.UNKNOWN_METRIC)
    ]
    last = runtime.select(
        unknown_latency.model_copy(update={"missing_metrics": MissingMetricPolicy.LAST})
    )
    assert [row.key.id for row in (last.selected, *last.alternatives) if row] == [
        "current",
        "expired",
    ]


A, U, D, K = (
    AvailabilityStatus.AVAILABLE,
    AvailabilityStatus.UNAVAILABLE,
    AvailabilityStatus.DEGRADED,
    AvailabilityStatus.UNKNOWN,
)
FRESH_AT, STALE_AT, FUTURE_AT = NOW - timedelta(minutes=5), NOW - 2 * HOUR, NOW + HOUR


@pytest.mark.parametrize(
    ("declared", "observed", "max_age", "expected", "freshness"),
    [
        (U, (STALE_AT, A), HOUR, U, FreshnessStatus.STALE),
        (U, (FRESH_AT, A), HOUR, U, FreshnessStatus.FRESH),
        (U, None, HOUR, U, FreshnessStatus.MISSING),
        (U, (FUTURE_AT, A), None, U, FreshnessStatus.FUTURE),
        (A, (STALE_AT, U), HOUR, K, FreshnessStatus.STALE),
        (A, (FRESH_AT, U), HOUR, U, FreshnessStatus.FRESH),
        (K, (STALE_AT, A), HOUR, K, FreshnessStatus.STALE),
        (K, (FRESH_AT, A), HOUR, A, FreshnessStatus.FRESH),
        (D, (STALE_AT, A), HOUR, K, FreshnessStatus.STALE),
        (A, (FUTURE_AT, A), HOUR, K, FreshnessStatus.FUTURE),
        (A, (FUTURE_AT, A), None, K, FreshnessStatus.FUTURE),
    ],
)
@pytest.mark.parametrize("require_available", [True, False])
def test_declaration_and_freshness_precedence_for_availability(
    runtime, declared, observed, max_age, expected, freshness, require_available
):
    profile = LLMProfile(model_id="llm", name="LLM", availability=declared)
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    if observed is not None:
        evidence = _availability(observed[0], observed[1])
        runtime.record_evidence(RecordEvidenceRequest(key=profile.key, evidence=evidence))
    policy = FreshnessPolicy(max_availability_age=max_age)
    result = _evaluate(runtime, profile.key, require_available=require_available, freshness=policy)
    assert result.evidence.availability == expected
    assert _freshness(result, "availability").status == freshness
    used = declared != U and freshness == FreshnessStatus.FRESH
    assert (result.evidence.availability_evidence is not None) is used
    check = result.checks[1]
    field = "profile.availability" if declared == U else "availability"
    assert check.field == field
    if expected == A:
        assert (check.status, result.eligible) == ("passed", True)
    elif expected == K and not require_available:
        assert (check.status, result.eligible) == ("unknown_allowed", True)
    else:
        code = (
            {
                FreshnessStatus.STALE: RejectionCode.STALE_EVIDENCE,
                FreshnessStatus.FUTURE: RejectionCode.FUTURE_EVIDENCE,
            }.get(freshness)
            if expected == K
            else RejectionCode.UNAVAILABLE
        )
        assert (check.status, result.eligible) == ("rejected", False)
        assert [(item.code, item.field) for item in result.rejections] == [(code, field)]


@pytest.mark.parametrize("require_available", [True, False])
def test_declared_unavailable_deployment_is_never_selected(runtime, require_available):
    for model_id, declared, latency in (("disabled", U, 5), ("standby", A, 50)):
        profile = LLMProfile(model_id=model_id, name=model_id, availability=declared)
        runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
        runtime.refresh(
            RefreshRequest(
                key=profile.key,
                evidence=(
                    _availability(STALE_AT),
                    _availability(FRESH_AT),
                    _latency(FRESH_AT, latency),
                ),
            )
        )
    constraints = SelectionConstraints(
        require_available=require_available,
        freshness=FreshnessPolicy(max_availability_age=HOUR),
    )
    decision = runtime.select(
        ModelSelectionRequest(strategy="latency_first", constraints=constraints, evaluated_at=NOW)
    )
    assert decision.selected is not None
    assert decision.selected.key.id == "standby"
    assert decision.alternatives == ()
    assert [
        (row.key.id, [(r.code, r.field) for r in row.rejections]) for row in decision.rejected
    ] == [("disabled", [(RejectionCode.UNAVAILABLE, "profile.availability")])]
    discovered = runtime.discover(ModelDiscoveryRequest(constraints=constraints, evaluated_at=NOW))
    assert [item.key.id for item in discovered.matches] == ["standby"]

    # Migration path: declaring unknown re-enables it, and recorded evidence decides again.
    enabled = LLMProfile(model_id="disabled", name="disabled")
    runtime.update(ModelUpdateRequest(profile=enabled))
    reselected = runtime.select(
        ModelSelectionRequest(strategy="latency_first", constraints=constraints, evaluated_at=NOW)
    )
    assert reselected.selected is not None
    assert reselected.selected.key.id == "disabled"
    assert reselected.selected.evaluation.evidence.availability == A


def _quality(at, score=0.9):
    return BenchmarkEvidence(
        benchmark="suite",
        task="coding",
        score=score,
        source=EvidenceSource.MEASURED,
        observed_at=at,
        reference="lab",
    )


_KINDS = {
    "availability": (
        lambda at: _availability(at),
        "availability",
        {"require_available": True},
        "availability",
    ),
    "performance": (
        lambda at: _latency(at, 10),
        "performance.p95_latency_ms",
        {"max_latency_ms": 50},
        "max_latency_ms",
    ),
    "benchmark": (
        lambda at: _quality(at),
        "benchmark.suite",
        {"min_quality": 0.5},
        "min_quality",
    ),
}
_STRICT = FreshnessPolicy(
    max_availability_age=HOUR, max_performance_age=HOUR, max_benchmark_age=HOUR
)


@pytest.mark.parametrize("kind", list(_KINDS))
@pytest.mark.parametrize(
    ("times", "status", "shown", "code"),
    [
        ((), FreshnessStatus.MISSING, None, None),
        ((STALE_AT,), FreshnessStatus.STALE, STALE_AT, RejectionCode.STALE_EVIDENCE),
        ((FUTURE_AT,), FreshnessStatus.FUTURE, FUTURE_AT, RejectionCode.FUTURE_EVIDENCE),
        ((STALE_AT, FUTURE_AT), FreshnessStatus.FUTURE, FUTURE_AT, RejectionCode.FUTURE_EVIDENCE),
        ((FUTURE_AT, STALE_AT), FreshnessStatus.FUTURE, FUTURE_AT, RejectionCode.FUTURE_EVIDENCE),
        (
            (STALE_AT - HOUR, STALE_AT, FUTURE_AT + HOUR, FUTURE_AT),
            FreshnessStatus.FUTURE,
            FUTURE_AT + HOUR,
            RejectionCode.FUTURE_EVIDENCE,
        ),
        ((FRESH_AT, STALE_AT, FUTURE_AT), FreshnessStatus.FRESH, FRESH_AT, None),
    ],
)
def test_newest_unusable_observation_sets_freshness_for_every_kind(
    runtime, profile, kind, times, status, shown, code
):
    factory, field, limit, check = _KINDS[kind]
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    if times:
        runtime.refresh(
            RefreshRequest(key=profile.key, evidence=tuple(factory(at) for at in times))
        )
    result = _evaluate(
        runtime,
        profile.key,
        task="coding",
        requirements=LLMRequirements(benchmark="suite"),
        freshness=_STRICT,
        **limit,
    )
    entries = {item.field: item for item in result.evidence.freshness}
    if kind == "performance" and not times:
        # Performance reports freshness only for metrics that have observations.
        assert field not in entries
    else:
        fresh = entries[field]
        assert (fresh.status, fresh.observed_at) == (status, shown)
        assert fresh.age == (NOW - shown if shown is not None else None)
    rejections = [(item.code, item.field) for item in result.rejections]
    if status == FreshnessStatus.FRESH:
        assert rejections == []
    elif status == FreshnessStatus.MISSING:
        missing = (
            RejectionCode.UNAVAILABLE if kind == "availability" else RejectionCode.UNKNOWN_METRIC
        )
        assert rejections == [(missing, check)]
    else:
        assert rejections == [(code, check)]


def test_equal_timestamp_unusable_observations_classify_deterministically(runtime, profile):
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    first, second = _latency(FUTURE_AT, 10), _latency(FUTURE_AT, 20)
    runtime.refresh(
        RefreshRequest(key=profile.key, evidence=(first, second, _latency(STALE_AT, 5)))
    )
    results = [
        _evaluate(runtime, profile.key, max_latency_ms=50, freshness=_STRICT) for _ in range(3)
    ]
    fresh = _freshness(results[0], "performance.p95_latency_ms")
    assert (fresh.status, fresh.observed_at) == (FreshnessStatus.FUTURE, FUTURE_AT)
    assert results[0].rejections[0].code == RejectionCode.FUTURE_EVIDENCE
    assert len({item.model_dump_json() for item in results}) == 1


@pytest.mark.parametrize(
    "policy",
    [
        {"max_availability_age": timedelta(0)},
        {"max_performance_age": -HOUR},
        {"max_future_skew": -timedelta(seconds=1)},
    ],
)
def test_freshness_bounds_keep_stale_evidence_older_than_future_evidence(policy):
    # Positive ages and a non-negative skew make every stale observation older than every
    # future-dated one, so the newest unusable observation is future whenever both exist.
    with pytest.raises(ValidationError):
        FreshnessPolicy.model_validate(policy)


def test_timestamps_normalize_to_utc_and_default_to_current_time(runtime, profile):
    india = timezone(timedelta(hours=5, minutes=30))
    observed = _availability(datetime(2026, 1, 1, 5, 30, tzinfo=india))
    assert observed.observed_at == datetime(2026, 1, 1, tzinfo=UTC)
    assert observed.observed_at.tzinfo is UTC
    request = ModelEvaluationRequest(key=profile.key, evaluated_at=observed.observed_at)
    assert request.evaluated_at is not None
    assert request.evaluated_at.tzinfo is UTC
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    before = datetime.now(UTC)
    result = runtime.evaluate(ModelEvaluationRequest(key=profile.key))
    assert before <= result.evaluated_at <= datetime.now(UTC)


def test_profile_and_history_evidence_compete_by_observation_time(runtime):
    newest, older = _latency(NOW - 2 * HOUR, 30), _latency(NOW - 3 * HOUR, 10)
    profile = LLMProfile(model_id="llm", name="LLM", performance=(newest,))
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    runtime.record_evidence(RecordEvidenceRequest(key=profile.key, evidence=older))
    result = _evaluate(runtime, profile.key, freshness=FreshnessPolicy(max_performance_age=HOUR))
    assert _freshness(result, "performance.p95_latency_ms").observed_at == newest.observed_at
    assert _evaluate(runtime, profile.key).evidence.performance == (newest,)


def test_profile_benchmarks_and_general_scores_rank_with_recorded_evidence(runtime, observed):
    def score(value, **values):
        return BenchmarkEvidence(
            benchmark="gpqa",
            observed_at=values.pop("observed_at", observed),
            reference=values.pop("reference", "model-card"),
            score=value,
            source=values.pop("source", EvidenceSource.DECLARED),
            **values,
        )

    profile = LLMProfile(
        model_id="llm",
        name="LLM",
        version="v1",
        benchmarks=(
            score(0.6),
            score(0.9, task="legal", model_version="v1"),
            score(1, task="code"),
        ),
    )
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))

    def quality(task):
        result = runtime.evaluate(
            ModelEvaluationRequest(
                key=profile.key, task=task, requirements=LLMRequirements(benchmark="gpqa")
            )
        )
        assert result.evidence.benchmark is not None
        return result.evidence.benchmark.score, result.evidence.benchmark.reference

    assert quality(None) == (0.6, "model-card")
    assert quality("support") == (0.6, "model-card")
    assert quality("legal") == (0.9, "model-card")
    runtime.record_evidence(
        RecordEvidenceRequest(
            key=profile.key,
            evidence=score(0.7, reference="eval-lab", source=EvidenceSource.MEASURED),
        )
    )
    assert quality("support") == (0.7, "eval-lab")
    assert quality("legal") == (0.9, "model-card")
