import pytest

from agmodelselect import Category, LanguageInput, LanguageOutput, ModelDescriptor, ModelKey


class Echo:
    def generate(self, request: LanguageInput) -> LanguageOutput:
        return LanguageOutput(category=request.category, text=request.prompt)


@pytest.fixture
def echo():
    return Echo()


@pytest.fixture
def descriptor():
    return ModelDescriptor(
        key=ModelKey(id="echo"),
        name="Echo",
        category=Category.LANGUAGE,
        metadata={"nested": {"labels": ["local"]}},
    )
