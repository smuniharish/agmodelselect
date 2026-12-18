"""Tests for the gateway adapter. Replace ``FakeClient`` with the project's fake."""

from __future__ import annotations

import asyncio
from contextlib import aclosing
from typing import TYPE_CHECKING

import pytest
from adapter_template import (
    ChatReply,
    GatewayAdapterRequest,
    GatewayError,
    Message,
    gateway_binding,
)

from agmodelselect import (
    Category,
    ErrorCode,
    ExecutionOptions,
    LanguageInput,
    LanguageOutput,
    Lifecycle,
    ModelDescriptor,
    ModelExecutionRequest,
    ModelHealthCheckRequest,
    ModelKey,
    ModelRegistrationRequest,
    ModelRuntime,
    ModelStreamRequest,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Sequence

KEY = ModelKey(id="gateway-small")


class FakeClient:
    def __init__(self, failures: Sequence[int] = (), *, alive: bool = True) -> None:
        self.failures = list(failures)
        self.alive = alive
        self.calls: list[list[Message]] = []

    def _reply(self, messages: Sequence[Message]) -> ChatReply:
        self.calls.append(list(messages))
        if self.failures:
            raise GatewayError(self.failures.pop(0))
        return ChatReply(
            text=f"echo: {messages[-1]['content']}", prompt_tokens=3, completion_tokens=2
        )

    def chat(self, *, model: str, messages: Sequence[Message]) -> ChatReply:
        return self._reply(messages)

    async def achat(self, *, model: str, messages: Sequence[Message]) -> ChatReply:
        return self._reply(messages)

    async def stream_chat(self, *, model: str, messages: Sequence[Message]) -> AsyncIterator[str]:
        for token in ("he", "llo"):
            yield token

    def ping(self) -> bool:
        return self.alive


def runtime_for(client: FakeClient, system_prompt: str | None = None) -> ModelRuntime:
    runtime = ModelRuntime()
    runtime.register(
        ModelRegistrationRequest(
            descriptor=ModelDescriptor(key=KEY, name="gateway small", category=Category.LANGUAGE),
            binding=gateway_binding(
                GatewayAdapterRequest(client=client, model="small", system_prompt=system_prompt)
            ),
        )
    )
    return runtime


def request(**options: object) -> ModelExecutionRequest:
    return ModelExecutionRequest(
        key=KEY,
        input=LanguageInput(prompt="hi"),
        options=ExecutionOptions.model_validate(options),
    )


def test_sync_execution_returns_text_and_reported_usage() -> None:
    client = FakeClient()
    result = runtime_for(client, system_prompt="Be brief.").execute(request())
    assert isinstance(result.output, LanguageOutput)
    assert result.output.text == "echo: hi"
    assert result.usage is not None
    assert (result.usage.input_units, result.usage.output_units, result.usage.unit) == (
        3,
        2,
        "tokens",
    )
    assert client.calls[0][0] == {"role": "system", "content": "Be brief."}


def test_async_execution_uses_the_async_client() -> None:
    result = asyncio.run(runtime_for(FakeClient()).aexecute(request()))
    assert isinstance(result.output, LanguageOutput)
    assert result.output.text == "echo: hi"


def test_transient_status_is_retried_only_when_authorized() -> None:
    once = runtime_for(FakeClient([503])).execute(request())
    assert once.error is not None
    assert len(once.metadata.attempts) == 1
    retried = runtime_for(FakeClient([503])).execute(request(max_attempts=2, idempotent=True))
    assert isinstance(retried.output, LanguageOutput)
    assert len(retried.metadata.attempts) == 2


def test_permanent_status_is_a_sanitized_backend_failure() -> None:
    client = FakeClient([400])
    result = runtime_for(client).execute(request(max_attempts=3, idempotent=True))
    assert result.error is not None
    assert result.error.code == ErrorCode.BACKEND_FAILURE
    assert "400" not in result.error.message
    assert len(client.calls) == 1


def test_streaming_yields_typed_chunks() -> None:
    async def collect() -> list[str]:
        runtime = runtime_for(FakeClient())
        stream = runtime.astream(ModelStreamRequest(key=KEY, input=LanguageInput(prompt="hi")))
        async with aclosing(stream) as chunks:
            return [
                chunk.output.text
                async for chunk in chunks
                if isinstance(chunk.output, LanguageOutput)
            ]

    assert asyncio.run(collect()) == ["he", "llo"]


@pytest.mark.parametrize(
    ("alive", "state"), [(True, Lifecycle.AVAILABLE), (False, Lifecycle.UNAVAILABLE)]
)
def test_health_probe_maps_liveness(alive: bool, state: Lifecycle) -> None:
    client = FakeClient(alive=alive)
    result = runtime_for(client).check_health(ModelHealthCheckRequest(key=KEY))
    assert result.checked
    assert result.model.lifecycle == state
    assert client.calls == []
