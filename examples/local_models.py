"""Run with: uv run python examples/local_models.py"""

from agmodelselect import (
    EmbeddingInput,
    EmbeddingOutput,
    LanguageInput,
    LanguageOutput,
    ModelDescriptor,
    ModelExecutionRequest,
    ModelKey,
    ModelRegistrationRequest,
    ModelRuntime,
    RankedDocument,
    RerankingInput,
    RerankingOutput,
)


class LocalLanguageModel:
    def generate(self, request: LanguageInput) -> LanguageOutput:
        return LanguageOutput(category=request.category, text=f"You said: {request.prompt}")


class FeatureEmbedding:
    def embed(self, request: EmbeddingInput) -> EmbeddingOutput:
        return EmbeddingOutput(
            vectors=tuple((float(len(text)), float(len(text.split()))) for text in request.texts)
        )


class WordOverlap:
    def rerank(self, request: RerankingInput) -> RerankingOutput:
        query = set(request.query.casefold().split())
        scores = sorted(
            (
                RankedDocument(index=index, score=len(query.intersection(doc.casefold().split())))
                for index, doc in enumerate(request.documents)
            ),
            key=lambda row: (-row.score, row.index),
        )
        return RerankingOutput(rankings=tuple(scores[: request.top_k]))


def main() -> None:
    runtime = ModelRuntime()
    for model, data in (
        (LocalLanguageModel(), LanguageInput(prompt="Hello")),
        (FeatureEmbedding(), EmbeddingInput(texts=("one word", "another"))),
        (WordOverlap(), RerankingInput(query="green", documents=("red", "green grass"), top_k=1)),
    ):
        key = ModelKey(id=data.category.value)
        runtime.register(
            ModelRegistrationRequest(
                descriptor=ModelDescriptor(
                    key=key, name=type(model).__name__, category=data.category
                ),
                model=model,
            )
        )
        result = runtime.execute(ModelExecutionRequest(key=key, input=data))
        if result.output is None:
            raise RuntimeError(result.error)
        print(f"{data.category.value}: {result.output.model_dump_json()}")


if __name__ == "__main__":
    main()
