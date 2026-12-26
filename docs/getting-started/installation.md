# Installation

AGModelSelect supports Python 3.12 to 3.14.

=== "pip"

    ```bash
    pip install agmodelselect
    ```

=== "uv"

    ```bash
    uv add agmodelselect
    ```

=== "Poetry"

    ```bash
    poetry add agmodelselect
    ```

No provider account, API key, or database is required. Your application installs and configures
its own frameworks and provider SDKs; AGModelSelect never imports them.

## Optional extras

| Extra | Installs | Use it for |
| --- | --- | --- |
| `observability` | [`agxai`](https://pypi.org/project/agxai/) | Recording selection decisions with the [AGXAI recorder](../guide/feedback.md#observability-with-agxai) |

```bash
pip install "agmodelselect[observability]"
```

## Dependencies

| Package | Version | Why |
| --- | --- | --- |
| [`feedback-manager`](https://pypi.org/project/feedback-manager/) | `>=0.4.1,<0.5` | Stores selection decisions and execution outcomes for [outcome feedback](../guide/feedback.md); in memory by default |
| [`pydantic`](https://pypi.org/project/pydantic/) | `>=2.14.4,<3` | Validated, immutable request and response contracts |

Feedback Manager itself depends on AGXAI and LearnWeave, which brings in RetrievalLoom, so they are
installed either way. Importing `agmodelselect` loads none of them; only
`agmodelselect.observability` imports AGXAI, and the extra declares that requirement.

## Verify the installation

```bash
python -c "from importlib.metadata import version; print(version('agmodelselect'))"
```

## Running the examples

The [examples](../examples/index.md) live in the source repository:

```bash
git clone https://github.com/smuniharish/agmodelselect.git
cd agmodelselect
uv sync
uv run python examples/quickstart.py
```

## Next steps

- [Quickstart](quickstart.md): register a deployment and select it.
- [Outcome feedback](../guide/feedback.md): rank by how earlier executions went.
