"""Typed narrowing helpers shared by the tests."""

from agmodelselect import EmbeddingOutput, LanguageOutput


def present[T](value: T | None) -> T:
    assert value is not None
    return value


def language(output: object) -> LanguageOutput:
    assert isinstance(output, LanguageOutput), output
    return output


def embedding(output: object) -> EmbeddingOutput:
    assert isinstance(output, EmbeddingOutput), output
    return output
