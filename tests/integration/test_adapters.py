import asyncio
import json
from types import SimpleNamespace

import pytest
from support import embedding, language, present

from agmodelselect import (
    AGModelSelectError,
    Category,
    EmbeddingInput,
    ErrorCode,
    LanguageInput,
    ModelDescriptor,
    ModelExecutionRequest,
    ModelKey,
    ModelRegistrationRequest,
    ModelRuntime,
)
from agmodelselect.integrations import (
    AdapterRequest,
    OpenAIResponsesRequest,
    agno_agent,
    langchain_chat,
    langchain_embeddings,
    openai_responses,
)


def setup(adapter, data=None):
    runtime = ModelRuntime()
    data = data if data is not None else LanguageInput(prompt="hello")
    key = ModelKey(id="adapter")
    runtime.register(
        ModelRegistrationRequest(
            descriptor=ModelDescriptor(key=key, name="Adapter", category=data.category),
            binding=adapter,
        )
    )
    return runtime, ModelExecutionRequest(key=key, input=data)


@pytest.mark.parametrize(
    ("factory", "adapter_request"),
    [
        (
            langchain_chat,
            AdapterRequest(
                model=SimpleNamespace(
                    invoke=lambda prompt: SimpleNamespace(content=prompt),
                )
            ),
        ),
        (
            agno_agent,
            AdapterRequest(
                model=SimpleNamespace(
                    run=lambda prompt: SimpleNamespace(content=prompt),
                )
            ),
        ),
    ],
)
def test_structural_text_adapters_work_without_sdk_imports(factory, adapter_request):
    runtime, call = setup(factory(adapter_request))
    assert language(runtime.execute(call).output).text == "hello"
    assert language(asyncio.run(runtime.aexecute(call)).output).text == "hello"


def test_unsupported_adapter_or_structured_output_is_rejected():
    for factory in (langchain_chat, langchain_embeddings):
        with pytest.raises(AGModelSelectError) as error:
            factory(AdapterRequest(model=object()))
        assert error.value.info.code == ErrorCode.INVALID_CONTRACT
    with pytest.raises(AGModelSelectError):
        openai_responses(OpenAIResponsesRequest(model="fake"))
    runtime, call = setup(
        langchain_chat(
            AdapterRequest(
                model=SimpleNamespace(ainvoke=lambda prompt: SimpleNamespace(content=prompt))
            )
        )
    )
    assert present(asyncio.run(runtime.aexecute(call)).error).code == ErrorCode.INVALID_OUTPUT
    runtime, call = setup(
        agno_agent(
            AdapterRequest(
                model=SimpleNamespace(
                    run=lambda _: SimpleNamespace(content={"text": "not a string"}),
                )
            )
        )
    )
    assert present(runtime.execute(call).error).code == ErrorCode.INVALID_OUTPUT


def test_installed_langchain_chat_and_embeddings():
    chat = pytest.importorskip("langchain_core.language_models.fake_chat_models")
    embeddings = pytest.importorskip("langchain_core.embeddings")

    # LangChain's FakeEmbeddings needs numpy, which langchain-core does not declare.
    class LocalEmbeddings(embeddings.Embeddings):
        def embed_documents(self, texts):
            return [[float(len(text)), 0.0, 1.0] for text in texts]

        def embed_query(self, text):
            return self.embed_documents([text])[0]

    runtime, call = setup(
        langchain_chat(
            AdapterRequest(
                model=chat.FakeListChatModel(responses=["one", "two"]),
            )
        )
    )
    assert language(runtime.execute(call).output).text == "one"
    assert language(asyncio.run(runtime.aexecute(call)).output).text == "two"
    runtime, call = setup(
        langchain_embeddings(
            AdapterRequest(
                model=LocalEmbeddings(),
            )
        ),
        EmbeddingInput(texts=("one", "two")),
    )
    for result in (runtime.execute(call), asyncio.run(runtime.aexecute(call))):
        assert [len(vector) for vector in embedding(result.output).vectors] == [3, 3]


def test_installed_agno_agent_uses_mock_provider():
    agent = pytest.importorskip("agno.agent")
    model = pytest.importorskip("agno.models.openai")
    sdk = pytest.importorskip("openai")
    httpx = pytest.importorskip("httpx2")

    def completion(request):
        assert request.url.path == "/v1/chat/completions"
        data = json.loads(request.content)
        assert data["messages"][-1]["content"] == "hello"
        return httpx.Response(
            200,
            json={
                "id": "local-completion",
                "object": "chat.completion",
                "created": 1,
                "model": "local",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "agent result"},
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
        )

    transport = httpx.MockTransport(completion)
    with sdk.OpenAI(
        api_key="offline-only",
        base_url="https://offline.invalid/v1",
        max_retries=0,
        http_client=httpx.Client(transport=transport),
    ) as client:
        local_agent = agent.Agent(
            model=model.OpenAIChat(id="local", client=client), telemetry=False
        )
        runtime, call = setup(agno_agent(AdapterRequest(model=local_agent)))
        assert language(runtime.execute(call).output).text == "agent result"

    async def scenario():
        async with sdk.AsyncOpenAI(
            api_key="offline-only",
            base_url="https://offline.invalid/v1",
            max_retries=0,
            http_client=httpx.AsyncClient(transport=transport),
        ) as client:
            local_agent = agent.Agent(
                model=model.OpenAIChat(id="local", async_client=client), telemetry=False
            )
            runtime, call = setup(agno_agent(AdapterRequest(model=local_agent)))
            return await runtime.aexecute(call)

    assert language(asyncio.run(scenario()).output).text == "agent result"


def test_installed_openai_responses_uses_mock_transport():
    sdk = pytest.importorskip("openai")
    httpx = pytest.importorskip("httpx2")

    def respond(request):
        assert request.url.path == "/v1/responses"
        assert json.loads(request.content) == {"input": "hello", "model": "local"}
        return httpx.Response(
            200,
            json={
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {"type": "output_text", "text": "SDK result", "annotations": []}
                        ],
                    }
                ]
            },
        )

    transport = httpx.MockTransport(respond)
    with sdk.OpenAI(
        api_key="offline-only",
        base_url="https://offline.invalid/v1",
        max_retries=0,
        http_client=httpx.Client(transport=transport),
    ) as client:
        runtime, call = setup(
            openai_responses(OpenAIResponsesRequest(model="local", client=client)),
            LanguageInput(category=Category.REASONING, prompt="hello"),
        )
        result = runtime.execute(call)
        assert present(result.output).category == Category.REASONING
        assert language(result.output).text == "SDK result"

    async def scenario():
        async with sdk.AsyncOpenAI(
            api_key="offline-only",
            base_url="https://offline.invalid/v1",
            max_retries=0,
            http_client=httpx.AsyncClient(transport=transport),
        ) as client:
            runtime, call = setup(
                openai_responses(OpenAIResponsesRequest(model="local", async_client=client))
            )
            return await runtime.aexecute(call)

    assert language(asyncio.run(scenario()).output).text == "SDK result"
