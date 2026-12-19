# Examples

Run the language, embedding, and reranking examples with just the core package:

```shell
uv run python examples/local_models.py
uv run python examples/persistent_registry.py
```

Run the offline framework examples from the repository. No provider API key is required:

```shell
uv run --extra langchain python examples/optional_models.py langchain
uv run --extra agno --extra openai python examples/optional_models.py agno
```
