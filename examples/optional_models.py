"""Run one optional, offline framework example: langchain or agno."""

import argparse

from agmodelselect import (
    ExecutionBinding,
    LanguageInput,
    ModelDescriptor,
    ModelExecutionRequest,
    ModelKey,
    ModelRegistrationRequest,
    ModelRuntime,
)
from agmodelselect.integrations import (
    AdapterRequest,
    agno_agent,
    langchain_chat,
)


def run_language(binding: ExecutionBinding) -> None:
    runtime = ModelRuntime()
    key = ModelKey(id="local")
    data = LanguageInput(prompt="Say hello")
    runtime.register(
        ModelRegistrationRequest(
            descriptor=ModelDescriptor(key=key, name="Local adapter", category=data.category),
            binding=binding,
        )
    )
    result = runtime.execute(ModelExecutionRequest(key=key, input=data))
    if result.output is None:
        raise RuntimeError(result.error)
    print(result.output.model_dump_json())


def run_langchain() -> None:
    from langchain_core.language_models.fake_chat_models import FakeListChatModel

    run_language(langchain_chat(AdapterRequest(model=FakeListChatModel(responses=["Hello!"]))))


def run_agno() -> None:
    import httpx2 as httpx
    from agno.agent import Agent
    from agno.models.openai import OpenAIChat
    from openai import OpenAI

    def complete(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/v1/chat/completions":
            raise ValueError("Expected an offline chat completion")
        return httpx.Response(
            200,
            json={
                "id": "local",
                "object": "chat.completion",
                "created": 1,
                "model": "local",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "Hello from Agno!"},
                    }
                ],
            },
        )

    with OpenAI(
        api_key="offline-only",
        base_url="https://offline.invalid/v1",
        http_client=httpx.Client(transport=httpx.MockTransport(complete)),
        max_retries=0,
    ) as client:
        agent = Agent(model=OpenAIChat(id="local", client=client), telemetry=False)
        run_language(agno_agent(AdapterRequest(model=agent)))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    demos = {"langchain": run_langchain, "agno": run_agno}
    parser.add_argument("example", choices=tuple(demos))
    demos[parser.parse_args().example]()


if __name__ == "__main__":
    main()
