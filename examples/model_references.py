"""Register mock framework objects with no framework installed."""

from agmodelselect import (
    AGModelSelect,
    LLMProfile,
    ModelFilter,
    ModelRegistrationRequest,
    ModelSelectionRequest,
    SelectableLLM,
)


class LangChainLike:
    def invoke(self, prompt: str) -> str:
        raise AssertionError("Only the application may invoke this mock")


class AgnoLike:
    def run(self, prompt: str) -> str:
        raise AssertionError("Only the application may invoke this mock")


class CrewAILike:
    def call(self, prompt: str) -> str:
        raise AssertionError("Only the application may invoke this mock")


class CustomLLM:
    def complete(self, prompt: str) -> str:
        raise AssertionError("Only the application may invoke this mock")


class ProfiledLLM(SelectableLLM):
    def __init__(self, profile: LLMProfile, model: object) -> None:
        self._profile = profile
        self._model = model

    @property
    def profile(self) -> LLMProfile:
        return self._profile

    @property
    def model(self) -> object:
        return self._model


def main() -> None:
    runtime = AGModelSelect()
    for model_id, model in (
        ("langchain-like", LangChainLike()),
        ("agno-like", AgnoLike()),
        ("crewai-like", CrewAILike()),
        ("custom", CustomLLM()),
    ):
        profile = LLMProfile(model_id=model_id, name=model_id, groups={model_id})
        if model_id == "custom":
            runtime.register(ModelRegistrationRequest(candidate=ProfiledLLM(profile, model)))
        else:
            runtime.register(ModelRegistrationRequest(profile=profile, model=model))
        decision = runtime.select(ModelSelectionRequest(filters=ModelFilter(groups={model_id})))
        if decision.selected is None or decision.selected.model is not model:
            raise RuntimeError("Selection did not preserve the model reference")
        print(decision.selected.key.id)


if __name__ == "__main__":
    main()
