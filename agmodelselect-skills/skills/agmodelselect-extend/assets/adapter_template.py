"""Template: turn an in-house chat client into an agmodelselect ExecutionBinding.

The example client takes a list of chat messages and returns text plus token
counts. Replace ``ChatClient`` with the real client's shape and keep the
binding rules:

- Accept typed agmodelselect inputs and return typed outputs (or
  ``ModelOutput`` with ``Usage`` when the provider reports it).
- Raise ``RetryableModelError`` only for failures that are safe to repeat,
  such as rate limits or 503s. Every other exception becomes a sanitized
  ``backend_failure``.
- Keep credentials, telemetry, and provider retries in the client the
  application owns.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from agmodelselect import (
    ExecutionBinding,
    LanguageInput,
    LanguageOutput,
    Lifecycle,
    ModelHealthCheckRequest,
    ModelOutput,
    RetryableModelError,
    Usage,
)

Message = Mapping[str, str]
RETRYABLE_STATUS = frozenset({408, 429, 500, 502, 503, 504})


class GatewayError(Exception):
    """Error raised by the example client, carrying an HTTP-like status."""

    def __init__(self, status: int) -> None:
        super().__init__(f"gateway returned {status}")
        self.status = status


@dataclass(frozen=True)
class ChatReply:
    text: str
    prompt_tokens: int | None
    completion_tokens: int | None


class ChatClient(Protocol):
    """The subset of the in-house client the adapter relies on."""

    def chat(self, *, model: str, messages: Sequence[Message]) -> ChatReply: ...

    async def achat(self, *, model: str, messages: Sequence[Message]) -> ChatReply: ...

    def stream_chat(self, *, model: str, messages: Sequence[Message]) -> AsyncIterator[str]: ...

    def ping(self) -> bool: ...


@dataclass(frozen=True)
class GatewayAdapterRequest:
    """Everything needed to build one binding, passed as a single object."""

    client: ChatClient
    model: str
    system_prompt: str | None = None


def gateway_binding(request: GatewayAdapterRequest) -> ExecutionBinding:
    """Return sync, async, streaming, and health callables for one gateway model."""
    client, model = request.client, request.model

    def messages(data: LanguageInput) -> list[Message]:
        conversation: list[Message] = []
        if request.system_prompt:
            conversation.append({"role": "system", "content": request.system_prompt})
        conversation.append({"role": "user", "content": data.prompt})
        return conversation

    def output(data: LanguageInput, reply: ChatReply) -> ModelOutput:
        counted = reply.prompt_tokens is not None or reply.completion_tokens is not None
        return ModelOutput(
            output=LanguageOutput(text=reply.text, category=data.category),
            usage=Usage(
                input_units=reply.prompt_tokens,
                output_units=reply.completion_tokens,
                unit="tokens",
            )
            if counted
            else None,
        )

    def retryable(error: GatewayError) -> Exception:
        return RetryableModelError() if error.status in RETRYABLE_STATUS else error

    def execute(data: LanguageInput) -> ModelOutput:
        try:
            reply = client.chat(model=model, messages=messages(data))
        except GatewayError as error:
            raise retryable(error) from None
        return output(data, reply)

    async def aexecute(data: LanguageInput) -> ModelOutput:
        try:
            reply = await client.achat(model=model, messages=messages(data))
        except GatewayError as error:
            raise retryable(error) from None
        return output(data, reply)

    async def stream(data: LanguageInput) -> AsyncIterator[LanguageOutput]:
        async for delta in client.stream_chat(model=model, messages=messages(data)):
            yield LanguageOutput(text=delta, category=data.category)

    def health(_request: ModelHealthCheckRequest) -> Lifecycle:
        # A cheap liveness call, never a generation.
        return Lifecycle.AVAILABLE if client.ping() else Lifecycle.UNAVAILABLE

    return ExecutionBinding(
        executor=execute, async_executor=aexecute, streamer=stream, health_check=health
    )
