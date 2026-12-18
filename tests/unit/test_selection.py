import pytest
from hypothesis import given
from hypothesis import strategies as st
from support import present

from agmodelselect import (
    AGModelSelectError,
    Capability,
    CapabilityRequirements,
    Category,
    ErrorCode,
    EvaluationMetric,
    EvidenceSource,
    FallbackPolicy,
    FrameworkMetadata,
    HardConstraints,
    Lifecycle,
    Metric,
    MetricResult,
    MissingMetricPolicy,
    Modalities,
    Modality,
    ModelDescriptor,
    ModelDiscoveryRequest,
    ModelEvaluationRequest,
    ModelFilter,
    ModelKey,
    ModelLifecycleRequest,
    ModelRegistrationRequest,
    ModelRequirements,
    ModelRuntime,
    ModelSelectionRequest,
    ModelSelectionResult,
    ProviderMetadata,
    RejectionCode,
    RejectionReason,
    RuntimeConfig,
    SelectionPolicy,
    SoftPreferences,
    StandardCapability,
    Strategy,
)


def metric(name, value, source=EvidenceSource.DECLARED, *, task=None):
    return EvaluationMetric(metric=name, value=value, source=source, task=task)


def register(runtime, id_, *, model=None, category=Category.LANGUAGE, **fields):
    descriptor = ModelDescriptor(key=ModelKey(id=id_), name=id_, category=category, **fields)
    return runtime.register(ModelRegistrationRequest(descriptor=descriptor, model=model)).model


def test_discovery_composes_metadata_filters_modalities_and_constraints():
    runtime = ModelRuntime()
    caps = (Capability(id=StandardCapability.GENERATE_TEXT), Capability(id="custom.local"))
    common = {
        "capabilities": caps,
        "provider": ProviderMetadata(name="local"),
        "framework": FrameworkMetadata(name="python"),
        "modalities": Modalities(inputs={Modality.TEXT}, outputs={Modality.TEXT}),
        "tags": {"offline"},
        "metadata": {"tier": "test"},
        "metrics": (metric(Metric.COST, 0.01),),
    }
    expected = register(runtime, "expected", **common)
    register(runtime, "wrong-provider", **{**common, "provider": ProviderMetadata(name="remote")})
    register(runtime, "unknown-cost", **{**common, "metrics": ()})
    register(runtime, "wrong-category", category=Category.EMBEDDING, **common)
    register(runtime, "wrong-modality", **{**common, "modalities": Modalities()})
    register(runtime, "wrong-framework", **{**common, "framework": None})
    register(runtime, "wrong-metadata", **{**common, "metadata": {}})
    register(runtime, "missing-capability", **{**common, "capabilities": (caps[1],)})
    filters = ModelFilter(
        categories={Category.LANGUAGE},
        capabilities=CapabilityRequirements(required={"TEXT.GENERATE"}, optional={"custom.local"}),
        providers={"local"},
        frameworks={"python"},
        modalities=Modalities(inputs={Modality.TEXT}, outputs={Modality.TEXT}),
        lifecycles={Lifecycle.REGISTERED},
        tags={"offline"},
        metadata={"tier": "test"},
    )
    found = runtime.discover(
        ModelDiscoveryRequest(filters=filters, constraints=HardConstraints(max_cost=0.02))
    )
    assert found.total == 1
    assert found.matches[0].model == expected
    assert found.matches[0].matched_capabilities == {"text.generate", "custom.local"}
    assert (
        runtime.discover(
            ModelDiscoveryRequest(filters=filters, constraints=HardConstraints(max_cost=0))
        ).matches
        == ()
    )


def test_metadata_filters_do_not_conflate_json_types():
    runtime = ModelRuntime()
    register(runtime, "boolean", metadata={"data": [True]})
    register(runtime, "numeric", metadata={"data": [1]})
    found = runtime.discover(ModelDiscoveryRequest(filters=ModelFilter(metadata={"data": [True]})))
    assert [match.model.descriptor.key.id for match in found.matches] == ["boolean"]
    register(runtime, "nested", metadata={"limits": {"context": 8192}})
    register(runtime, "nested-float", metadata={"limits": {"context": 8192.0}})
    register(runtime, "nested-extra", metadata={"limits": {"context": 8192, "output": 1}})
    found = runtime.discover(
        ModelDiscoveryRequest(filters=ModelFilter(metadata={"limits": {"context": 8192}}))
    )
    assert [match.model.descriptor.key.id for match in found.matches] == ["nested"]


@pytest.mark.parametrize("task_first", [True, False])
def test_task_scoped_evidence_outranks_global_evidence_in_any_order(task_first):
    scoped = metric(Metric.QUALITY, 0.6, EvidenceSource.MEASURED, task="summary")
    general = metric(Metric.QUALITY, 0.9, EvidenceSource.MEASURED)
    runtime = ModelRuntime()
    model = register(runtime, "m", metrics=(scoped, general) if task_first else (general, scoped))
    result = runtime.evaluate(
        ModelEvaluationRequest(
            key=model.descriptor.key, requirements=ModelRequirements(task="summary")
        )
    )
    assert result.evidence.metrics == (scoped,)


def test_disabled_and_metadata_only_models_fail_availability_constraints(echo):
    runtime = ModelRuntime()
    disabled = register(runtime, "disabled", model=echo)
    runtime.transition(ModelLifecycleRequest(key=disabled.descriptor.key, state=Lifecycle.DISABLED))
    detached = register(runtime, "detached")
    requirements = ModelRequirements(constraints=HardConstraints(require_execution=True))
    reasons = {
        model.descriptor.key.id: {
            (why.code, why.field)
            for why in runtime.evaluate(
                ModelEvaluationRequest(key=model.descriptor.key, requirements=requirements)
            ).rejections
        }
        for model in (disabled, detached)
    }
    assert reasons == {
        "disabled": {(RejectionCode.UNAVAILABLE, "lifecycle")},
        "detached": {(RejectionCode.EXECUTION, "execution")},
    }
    assert runtime.select(ModelSelectionRequest(requirements=requirements)).selected is None


def test_evidence_source_task_scope_and_hard_constraints(echo):
    def evaluator(request):
        assert request.model.descriptor.key.id == "m"
        return MetricResult(
            metrics=(
                metric(Metric.QUALITY, 0.8, EvidenceSource.MEASURED, task="summary"),
                metric(Metric.QUALITY, 0.9, EvidenceSource.MEASURED, task="unrelated"),
                metric(Metric.LATENCY, 25, EvidenceSource.ESTIMATED),
            )
        )

    runtime = ModelRuntime(RuntimeConfig(evaluator=evaluator))
    model = register(
        runtime,
        "m",
        model=echo,
        requires_resources={"gpu"},
        metrics=(metric(Metric.QUALITY, 0.95),),
    )
    key = model.descriptor.key
    constraints = HardConstraints(
        min_quality=0.85,
        max_cost=0.02,
        require_healthy=True,
        require_execution=True,
    )
    result = runtime.evaluate(
        ModelEvaluationRequest(
            key=key, requirements=ModelRequirements(task="summary", constraints=constraints)
        )
    )
    assert not result.eligible
    assert result.evidence.metrics[0].source == EvidenceSource.MEASURED
    assert result.evidence.unknown_metrics == {Metric.COST, Metric.MEMORY}
    assert {(why.code, why.field) for why in result.rejections} == {
        (RejectionCode.RESOURCE, "gpu"),
        (RejectionCode.HEALTH, "lifecycle"),
        (RejectionCode.METRIC_LIMIT, "quality"),
        (RejectionCode.UNKNOWN_METRIC, "cost"),
    }
    runtime.transition(ModelLifecycleRequest(key=key, state=Lifecycle.AVAILABLE))
    result = runtime.evaluate(
        ModelEvaluationRequest(
            key=key,
            requirements=ModelRequirements(
                task="summary",
                constraints=HardConstraints(
                    min_quality=0.8,
                    available_resources={"gpu"},
                    require_healthy=True,
                    metric_sources={EvidenceSource.MEASURED},
                ),
            ),
        )
    )
    assert result.eligible
    assert len(result.evidence.metrics) == 1
    assert (
        runtime.discover(
            ModelDiscoveryRequest(
                constraints=HardConstraints(max_latency=30, available_resources={"gpu"})
            )
        ).total
        == 0
    )  # Discovery does not run the configured evaluator.


@pytest.mark.parametrize(
    ("strategy", "weights", "winner"),
    [
        (Strategy.QUALITY, None, "quality"),
        (Strategy.COST, None, "cheap"),
        (Strategy.LATENCY, None, "cheap"),
        (Strategy.BALANCED, None, "cheap"),
        (Strategy.CAPABILITY, None, "quality"),
        (Strategy.WEIGHTED, SoftPreferences(cost=0.5, quality=2, capabilities=2), "quality"),
    ],
)
def test_selection_strategies_with_explicit_fallback(strategy, weights, winner):
    class MustNotRun:
        def generate(self, request):
            raise AssertionError("selection must not call the model")

    runtime = ModelRuntime()
    register(
        runtime,
        "cheap",
        model=MustNotRun(),
        metrics=(metric(Metric.QUALITY, 0.8), metric(Metric.COST, 1), metric(Metric.LATENCY, 10)),
    )
    register(
        runtime,
        "quality",
        model=MustNotRun(),
        capabilities=(Capability(id="custom.bonus"),),
        metrics=(metric(Metric.QUALITY, 1), metric(Metric.COST, 3), metric(Metric.LATENCY, 30)),
    )
    register(
        runtime,
        "too-expensive",
        model=MustNotRun(),
        metrics=(metric(Metric.QUALITY, 1), metric(Metric.COST, 999), metric(Metric.LATENCY, 1)),
    )
    register(
        runtime,
        "not-attached",
        metrics=(metric(Metric.QUALITY, 0.2), metric(Metric.COST, 2), metric(Metric.LATENCY, 20)),
    )
    request = ModelSelectionRequest(
        requirements=ModelRequirements(
            filters=ModelFilter(capabilities=CapabilityRequirements(optional={"custom.bonus"})),
            constraints=HardConstraints(max_cost=5),
        ),
        policy=SelectionPolicy(strategy=strategy, weights=weights),
        fallback=FallbackPolicy(max_alternatives=2),
    )
    result = runtime.select(request)
    assert result.plan is not None
    assert present(result.selected).evaluation.model.descriptor.key.id == winner
    assert [target.key.id for target in present(result.plan).alternatives] == [
        {"cheap": "quality", "quality": "cheap"}[winner]
    ]
    assert result.rejected[0].rejections[0].code == RejectionCode.METRIC_LIMIT
    assert result == runtime.select(request)
    assert ModelSelectionResult.model_validate_json(result.model_dump_json()) == result


def test_missing_data_policies_and_no_selection():
    runtime = ModelRuntime()
    register(runtime, "a-unknown")
    register(runtime, "b-known", metrics=(metric(Metric.COST, 0),))
    for policy in (MissingMetricPolicy.IGNORE, MissingMetricPolicy.LAST):
        result = runtime.select(
            ModelSelectionRequest(
                policy=SelectionPolicy(strategy=Strategy.COST, missing_metrics=policy)
            )
        )
        assert present(result.selected).evaluation.model.descriptor.key.id == "b-known"
        assert result.alternatives[0].score is None
    result = runtime.select(
        ModelSelectionRequest(
            policy=SelectionPolicy(
                strategy=Strategy.BALANCED, missing_metrics=MissingMetricPolicy.REJECT
            )
        )
    )
    assert result.selected is None
    assert result.plan is None
    assert len(result.rejected) == 2
    assert all(not item.eligible for item in result.rejected)
    result = runtime.select(
        ModelSelectionRequest(
            policy=SelectionPolicy(
                strategy=Strategy.COST, missing_metrics=MissingMetricPolicy.REJECT
            )
        )
    )
    assert present(result.selected).evaluation.model.descriptor.key.id == "b-known"
    assert [(item.model.descriptor.key.id, item.rejections) for item in result.rejected] == [
        ("a-unknown", (RejectionReason(code=RejectionCode.UNKNOWN_METRIC, field="cost"),))
    ]
    with pytest.raises(AGModelSelectError) as error:
        runtime.select(ModelSelectionRequest(candidate_limit=1))
    assert error.value.info.code == ErrorCode.LIMIT_EXCEEDED


def test_fallback_excludes_other_categories(echo):
    runtime = ModelRuntime()
    register(runtime, "a-primary", category=Category.EMBEDDING, model=Unused())
    register(runtime, "b-incompatible", category=Category.RERANKING, model=Unused())
    register(runtime, "c-language", model=echo)
    register(runtime, "d-compatible", category=Category.EMBEDDING, model=Unused())
    result = runtime.select(ModelSelectionRequest(fallback=FallbackPolicy(max_alternatives=5)))
    assert len(result.alternatives) == 3
    assert [target.key.id for target in present(result.plan).alternatives] == ["d-compatible"]


class Unused:
    def embed(self, request):
        raise AssertionError("selection must not invoke models")

    rerank = embed


@given(st.permutations(("z", "a", "m", "x")))
def test_equal_evidence_tie_break_independent_of_registration_order(order):
    runtime = ModelRuntime()
    for item in order:
        register(runtime, item, metrics=(metric(Metric.QUALITY, 0.5),))
    result = runtime.select(
        ModelSelectionRequest(policy=SelectionPolicy(strategy=Strategy.QUALITY))
    )
    assert [
        row.evaluation.model.descriptor.key.id
        for row in (present(result.selected), *result.alternatives)
    ] == sorted(order)


def _raises(request):
    raise RuntimeError("secret provider message")


def _plain_mapping(request):
    return {"metrics": ()}


def _unvalidated(request):
    # ``model_construct`` skips validation, as an untrusted evaluator might.
    invalid = EvaluationMetric.model_construct(
        metric=Metric.QUALITY, value=5, source=EvidenceSource.MEASURED
    )
    return MetricResult.model_construct(metrics=(invalid,))


@pytest.mark.parametrize(
    ("evaluator", "code"),
    [
        (_raises, ErrorCode.BACKEND_FAILURE),
        (_plain_mapping, ErrorCode.INVALID_OUTPUT),
        (_unvalidated, ErrorCode.INVALID_OUTPUT),
    ],
)
def test_untrusted_evaluator_failures_are_structured(evaluator, code):
    runtime = ModelRuntime(RuntimeConfig(evaluator=evaluator))
    model = register(runtime, "x")
    with pytest.raises(AGModelSelectError) as exc:
        runtime.evaluate(ModelEvaluationRequest(key=model.descriptor.key))
    assert exc.value.info.code == code
    assert "secret" not in str(exc.value)
