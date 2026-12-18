"""Tests that pin an application's model-selection policy to agmodelselect's guarantees.

Copy this file into the project's tests. Replace the bodies of
``build_runtime`` and ``selection_request`` with the project's real
registration code and selection request; keep the tests unchanged. The
example bodies below are runnable so the template passes as shipped.
"""

from __future__ import annotations

import pytest

from agmodelselect import (
    Category,
    EvaluationMetric,
    EvidenceSource,
    FallbackPolicy,
    HardConstraints,
    LanguageInput,
    LanguageOutput,
    Metric,
    ModelDescriptor,
    ModelEvaluationRequest,
    ModelKey,
    ModelRegistrationRequest,
    ModelRequirements,
    ModelRuntime,
    ModelSelectionRequest,
    SelectionPolicy,
    Strategy,
)

CALLS: list[str] = []


class _Model:
    def __init__(self, name: str) -> None:
        self.name = name

    def generate(self, request: LanguageInput) -> LanguageOutput:
        CALLS.append(self.name)
        return LanguageOutput(text=request.prompt)


def build_runtime() -> ModelRuntime:
    """Return a runtime registered exactly as the application registers models."""
    runtime = ModelRuntime()
    for name, cost, quality in (("fast", 0.001, 0.7), ("smart", 0.004, 0.9), ("huge", 0.09, 0.99)):
        runtime.register(
            ModelRegistrationRequest(
                descriptor=ModelDescriptor(
                    key=ModelKey(id=name),
                    name=name,
                    category=Category.LANGUAGE,
                    metrics=(
                        EvaluationMetric(
                            metric=Metric.COST, value=cost, source=EvidenceSource.DECLARED
                        ),
                        EvaluationMetric(
                            metric=Metric.QUALITY, value=quality, source=EvidenceSource.DECLARED
                        ),
                    ),
                ),
                model=_Model(name),
            )
        )
    return runtime


def selection_request() -> ModelSelectionRequest:
    """Return the application's real selection request."""
    return ModelSelectionRequest(
        requirements=ModelRequirements(
            constraints=HardConstraints(max_cost=0.01, require_execution=True)
        ),
        policy=SelectionPolicy(strategy=Strategy.QUALITY),
        fallback=FallbackPolicy(max_alternatives=1),
    )


@pytest.fixture
def runtime() -> ModelRuntime:
    CALLS.clear()
    return build_runtime()


def test_a_model_is_selected(runtime: ModelRuntime) -> None:
    assert runtime.select(selection_request()).selected is not None


def test_selected_and_alternatives_are_eligible(runtime: ModelRuntime) -> None:
    request = selection_request()
    decision = runtime.select(request)
    chosen = [decision.selected, *decision.alternatives]
    for candidate in chosen:
        assert candidate is not None
        check = runtime.evaluate(
            ModelEvaluationRequest(
                key=candidate.evaluation.model.descriptor.key,
                requirements=request.requirements,
            )
        )
        assert check.eligible
        assert not check.rejections


def test_rejected_models_have_reasons_and_are_never_selected(runtime: ModelRuntime) -> None:
    decision = runtime.select(selection_request())
    picked = {
        candidate.evaluation.model.descriptor.key
        for candidate in (decision.selected, *decision.alternatives)
        if candidate is not None
    }
    for rejected in decision.rejected:
        assert rejected.rejections
        assert rejected.model.descriptor.key not in picked


def test_selection_is_deterministic(runtime: ModelRuntime) -> None:
    first = runtime.select(selection_request())
    second = runtime.select(selection_request())
    assert first.model_dump(exclude={"plan"}) == second.model_dump(exclude={"plan"})


def test_selection_never_executes_a_model(runtime: ModelRuntime) -> None:
    runtime.select(selection_request())
    assert CALLS == []


def test_fallback_plan_stays_within_the_selected_category(runtime: ModelRuntime) -> None:
    decision = runtime.select(selection_request())
    if decision.plan is None:
        pytest.skip("the policy does not produce an execution plan")
    assert decision.selected is not None
    category = decision.selected.evaluation.model.descriptor.category
    eligible = {
        candidate.evaluation.model.descriptor.key: candidate.evaluation.model.descriptor.category
        for candidate in decision.alternatives
    }
    assert decision.plan.primary.key == decision.selected.evaluation.model.descriptor.key
    for target in decision.plan.alternatives:
        assert eligible[target.key] == category


def test_impossible_requirements_return_an_explicit_no_selection(runtime: ModelRuntime) -> None:
    request = selection_request()
    impossible = request.model_copy(
        update={
            "requirements": request.requirements.model_copy(
                update={"constraints": HardConstraints(min_quality=1.0, max_cost=0.0)}
            )
        }
    )
    decision = runtime.select(impossible)
    assert decision.selected is None
    assert decision.plan is None
    assert decision.rejected
    assert all(rejected.rejections for rejected in decision.rejected)
