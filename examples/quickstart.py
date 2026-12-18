"""Select a language model under hard limits, inspect the decision, then execute it.

Run with: uv run python examples/quickstart.py
"""

from agmodelselect import (
    Capability,
    CapabilityRequirements,
    Category,
    EvaluationMetric,
    EvidenceSource,
    ExecutionOptions,
    FallbackPolicy,
    HardConstraints,
    LanguageInput,
    LanguageOutput,
    Metric,
    ModelDescriptor,
    ModelExecutionRequest,
    ModelFilter,
    ModelKey,
    ModelRegistrationRequest,
    ModelRequirements,
    ModelRuntime,
    ModelSelectionRequest,
    SelectionPolicy,
    StandardCapability,
    Strategy,
)


class EchoModel:
    """Stands in for a real client; any object with ``generate`` works."""

    def __init__(self, name: str) -> None:
        self.name = name

    def generate(self, request: LanguageInput) -> LanguageOutput:
        return LanguageOutput(category=request.category, text=f"[{self.name}] {request.prompt}")


def descriptor(model_id: str, quality: float, cost: float | None) -> ModelDescriptor:
    metrics = [
        EvaluationMetric(metric=Metric.QUALITY, value=quality, source=EvidenceSource.MEASURED)
    ]
    if cost is not None:
        metrics.append(
            EvaluationMetric(metric=Metric.COST, value=cost, source=EvidenceSource.DECLARED)
        )
    return ModelDescriptor(
        key=ModelKey(id=model_id),
        name=model_id,
        category=Category.LANGUAGE,
        capabilities=(Capability(id=StandardCapability.GENERATE_TEXT),),
        metrics=tuple(metrics),
    )


# --8<-- [start:main]
def main() -> None:
    runtime = ModelRuntime()
    for model_id, quality, cost in (
        ("small", 0.71, 0.0004),
        ("large", 0.92, 0.0030),
        ("mystery", 0.99, None),
    ):
        runtime.register(
            ModelRegistrationRequest(
                descriptor=descriptor(model_id, quality, cost), model=EchoModel(model_id)
            )
        )

    decision = runtime.select(
        ModelSelectionRequest(
            requirements=ModelRequirements(
                filters=ModelFilter(
                    categories=frozenset({Category.LANGUAGE}),
                    capabilities=CapabilityRequirements(
                        required=frozenset({StandardCapability.GENERATE_TEXT.value})
                    ),
                ),
                constraints=HardConstraints(max_cost=0.002, require_execution=True),
            ),
            policy=SelectionPolicy(strategy=Strategy.QUALITY),
            fallback=FallbackPolicy(max_alternatives=1),
        )
    )

    if decision.selected is None or decision.plan is None:
        raise SystemExit(f"No eligible model: {decision.explanation}")
    print("selected:", decision.selected.evaluation.model.descriptor.key.id)
    for rejected in decision.rejected:
        codes = ", ".join(reason.code.value for reason in rejected.rejections)
        print("rejected:", rejected.model.descriptor.key.id, f"({codes})")

    result = runtime.execute(
        ModelExecutionRequest(
            plan=decision.plan,
            input=LanguageInput(prompt="Hello"),
            options=ExecutionOptions(idempotent=True, allow_fallback=True, timeout=30),
        )
    )
    if not isinstance(result.output, LanguageOutput):
        raise SystemExit(f"Execution failed: {result.error}")
    print("output:", result.output.text)


# --8<-- [end:main]


if __name__ == "__main__":
    main()
