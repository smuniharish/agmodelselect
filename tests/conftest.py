from datetime import UTC, datetime

import pytest

from agmodelselect import AGModelSelect, LLMProfile


@pytest.fixture
def runtime():
    return AGModelSelect()


@pytest.fixture
def profile():
    return LLMProfile(model_id="llm", name="LLM", metadata={"audit": {"labels": ["selection"]}})


@pytest.fixture
def observed():
    return datetime(2026, 1, 1, tzinfo=UTC)
