"""Run with: uv run python examples/persistent_registry.py"""

import tempfile
from pathlib import Path

from agmodelselect import (
    Category,
    LanguageInput,
    LanguageOutput,
    ModelDescriptor,
    ModelExecutionRequest,
    ModelGetRequest,
    ModelKey,
    ModelListRequest,
    ModelRegistrationRequest,
    ModelRuntime,
    ModelUpdateRequest,
    RuntimeConfig,
)
from agmodelselect.stores.sqlite import SQLiteMetadataStore, SQLiteStoreConfig


class Greeter:
    def generate(self, request: LanguageInput) -> LanguageOutput:
        return LanguageOutput(category=request.category, text=f"Hello, {request.prompt}")


# Trusted application code decides which object serves each key; never import from metadata.
FACTORIES = {"greeter": Greeter}


def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        config = SQLiteStoreConfig(path=Path(directory) / "registry.sqlite3")
        key = ModelKey(id="greeter")

        with SQLiteMetadataStore(config) as store:
            runtime = ModelRuntime(RuntimeConfig(store=store))
            descriptor = ModelDescriptor(key=key, name="Greeter", category=Category.LANGUAGE)
            runtime.register(ModelRegistrationRequest(descriptor=descriptor, model=Greeter()))

        # A new process: metadata survives, the live object does not.
        with SQLiteMetadataStore(config) as store:
            runtime = ModelRuntime(RuntimeConfig(store=store))
            attached = runtime.get(ModelGetRequest(key=key)).execution_attached
            print(f"after restart: attached={attached}")
            for record in runtime.list(ModelListRequest()).models:
                model = FACTORIES[record.descriptor.key.id]()
                runtime.update(ModelUpdateRequest(descriptor=record.descriptor, model=model))
            result = runtime.execute(
                ModelExecutionRequest(key=key, input=LanguageInput(prompt="again"))
            )
            if not isinstance(result.output, LanguageOutput):
                raise RuntimeError(result.error)
            print(f"after reattach: {result.output.text}")


if __name__ == "__main__":
    main()
