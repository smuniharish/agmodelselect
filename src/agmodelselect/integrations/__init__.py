"""Optional bridges for specific, documented framework interfaces."""

import inspect
from collections.abc import Callable

from pydantic import Field

from ..categories import EmbeddingInput, EmbeddingOutput, LanguageInput, LanguageOutput
from ..contracts import Contract, Identifier
from ..errors import ErrorCode, failure
from ..operations import ExecutionBinding


class AdapterRequest(Contract):
    """Framework object to adapt into an execution binding."""

    model: object = Field(exclude=True, repr=False)


class OpenAIResponsesRequest(Contract):
    """OpenAI model name and explicitly supplied Responses API clients."""

    model: Identifier
    client: object | None = Field(default=None, exclude=True, repr=False)
    async_client: object | None = Field(default=None, exclude=True, repr=False)


def _find(model: object, method: str) -> Callable[..., object] | None:
    callback = getattr(model, method, None)
    return callback if callable(callback) else None


def _text(raw: object, field: str | None, request: LanguageInput) -> LanguageOutput:
    value = getattr(raw, field, None) if field else raw
    if not isinstance(value, str):
        raise failure(ErrorCode.INVALID_OUTPUT, "Expected a text response from the integration")
    return LanguageOutput(category=request.category, text=value)


async def _await(raw: object) -> object:
    if inspect.isawaitable(raw):
        value: object = await raw
        return value
    raise failure(ErrorCode.INVALID_OUTPUT, "Expected an awaitable from the integration")


def _chat(
    model: object, sync_name: str, async_name: str | None, field: str | None
) -> ExecutionBinding:
    sync = _find(model, sync_name)
    asynchronous = _find(model, async_name) if async_name else None
    if sync is None and asynchronous is None:
        raise failure(ErrorCode.INVALID_CONTRACT, "Object lacks the supported text interface")

    def generate(request: LanguageInput) -> LanguageOutput:
        assert sync is not None
        return _text(sync(request.prompt), field, request)

    async def agenerate(request: LanguageInput) -> LanguageOutput:
        assert asynchronous is not None
        return _text(await _await(asynchronous(request.prompt)), field, request)

    return ExecutionBinding(
        executor=generate if sync is not None else None,
        async_executor=agenerate if asynchronous is not None else None,
    )


def langchain_chat(request: AdapterRequest) -> ExecutionBinding:
    """Adapt text-only ``BaseChatModel.invoke`` and ``ainvoke``."""
    return _chat(request.model, "invoke", "ainvoke", "content")


def langchain_embeddings(request: AdapterRequest) -> ExecutionBinding:
    """Adapt LangChain document batch embeddings (not ``embed_query``)."""
    sync = _find(request.model, "embed_documents")
    asynchronous = _find(request.model, "aembed_documents")
    if sync is None and asynchronous is None:
        raise failure(ErrorCode.INVALID_CONTRACT, "Object lacks the supported embeddings interface")

    def normalized(value: object) -> EmbeddingOutput:
        return EmbeddingOutput.model_validate({"vectors": value})

    def embed(data: EmbeddingInput) -> EmbeddingOutput:
        assert sync is not None
        return normalized(sync(list(data.texts)))

    async def aembed(data: EmbeddingInput) -> EmbeddingOutput:
        assert asynchronous is not None
        return normalized(await _await(asynchronous(list(data.texts))))

    return ExecutionBinding(
        executor=embed if sync is not None else None,
        async_executor=aembed if asynchronous is not None else None,
    )


def agno_agent(request: AdapterRequest) -> ExecutionBinding:
    """Adapt non-streaming Agno ``Agent`` runs with string content."""
    return _chat(request.model, "run", "arun", "content")


def openai_responses(request: OpenAIResponsesRequest) -> ExecutionBinding:
    """Adapt the text path of explicitly supplied OpenAI Responses API clients."""
    sync = _find(getattr(request.client, "responses", None), "create")
    asynchronous = _find(getattr(request.async_client, "responses", None), "create")
    if (
        (request.client is not None and sync is None)
        or (request.async_client is not None and asynchronous is None)
        or (sync is None and asynchronous is None)
    ):
        raise failure(ErrorCode.INVALID_CONTRACT, "Expected a Responses API client")

    def generate(data: LanguageInput) -> LanguageOutput:
        assert sync is not None
        return _text(sync(model=request.model, input=data.prompt), "output_text", data)

    async def agenerate(data: LanguageInput) -> LanguageOutput:
        assert asynchronous is not None
        raw = await _await(asynchronous(model=request.model, input=data.prompt))
        return _text(raw, "output_text", data)

    return ExecutionBinding(
        executor=generate if sync is not None else None,
        async_executor=agenerate if asynchronous is not None else None,
    )


__all__ = [
    "AdapterRequest",
    "OpenAIResponsesRequest",
    "agno_agent",
    "langchain_chat",
    "langchain_embeddings",
    "openai_responses",
]
