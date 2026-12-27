"""Select between two existing models; the application keeps calling the one returned."""

from agmodelselect import (
    AGModelSelect,
    Capability,
    LLMProfile,
    LLMRequirements,
    ModelRegistrationRequest,
    ModelSelectionRequest,
    TokenEstimate,
)


def main() -> None:
    fast_llm, reasoning_llm = object(), object()  # Replace with your existing models or clients.

    runtime = AGModelSelect()
    runtime.register(
        ModelRegistrationRequest(
            profile=LLMProfile(
                model_id="fast", name="Fast", context_window=8_000, max_output_tokens=2_000
            ),
            model=fast_llm,
        )
    )
    runtime.register(
        ModelRegistrationRequest(
            profile=LLMProfile(
                model_id="reasoner",
                name="Reasoner",
                context_window=128_000,
                max_output_tokens=8_000,
                capabilities=(Capability(id="reasoning"),),
            ),
            model=reasoning_llm,
        )
    )

    decision = runtime.select(
        ModelSelectionRequest(
            task="contract-review",
            requirements=LLMRequirements(
                capabilities=frozenset({"reasoning"}),
                tokens=TokenEstimate(input_tokens=20_000, output_tokens=1_000),
            ),
        )
    )

    if decision.selected is None or decision.selected.model is not reasoning_llm:
        raise RuntimeError("The original eligible model was not selected")
    print("selected:", decision.selected.key.id)
    for rejected in decision.rejected:
        print("rejected:", rejected.key.id, [reason.code.value for reason in rejected.rejections])


if __name__ == "__main__":
    main()
