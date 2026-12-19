"""Select an existing model; the application retains ownership of invocation."""

from agmodelselect import (
    AGModelSelect,
    Capability,
    LLMProfile,
    LLMRequirements,
    ModelRegistrationRequest,
    ModelSelectionRequest,
    SelectionConstraints,
    TokenEstimate,
)


def main() -> None:
    runtime = AGModelSelect()
    existing_model = object()  # Replace with the application's actual LLM instance.
    runtime.register(
        ModelRegistrationRequest(
            profile=LLMProfile(
                model_id="reasoner",
                name="Local reasoning deployment",
                deployment="production",
                capabilities=(Capability(id="reasoning"),),
                context_window=32_000,
                max_output_tokens=2_000,
            ),
            model=existing_model,
        )
    )
    decision = runtime.select(
        ModelSelectionRequest(
            task="reasoning",
            requirements=LLMRequirements(
                capabilities={"reasoning"},
                tokens=TokenEstimate(input_tokens=2_000, output_tokens=500),
            ),
            constraints=SelectionConstraints(allowed_model_ids={"reasoner"}),
        )
    )
    if decision.selected is None or decision.selected.model is not existing_model:
        raise RuntimeError("The original eligible model was not selected")
    print(decision.selected.key.id)


if __name__ == "__main__":
    main()
