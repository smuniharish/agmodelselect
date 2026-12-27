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

## Dependencies

| Package | Version | Why |
| --- | --- | --- |
| [`agxai`](https://pypi.org/project/agxai/) | `>=2.0.2,<3` | Recording selection decisions with the [AGXAI recorder](../guide/feedback.md#observability-with-agxai); Feedback Manager requires it too |
| [`feedback-manager`](https://pypi.org/project/feedback-manager/) | `>=0.4.1,<0.5` | Stores selection decisions and execution outcomes for [outcome feedback](../guide/feedback.md); in memory by default |
| [`pydantic`](https://pypi.org/project/pydantic/) | `>=2.14.4,<3` | Validated, immutable request and response contracts |

Feedback Manager also depends on LearnWeave, which brings in RetrievalLoom, so those are
installed too. `import agmodelselect` loads none of LearnWeave, RetrievalLoom, or AGXAI: only the
opt-in modules `agmodelselect.learning` (the [LearnWeave bridge](../guide/feedback.md#learning-with-learnweave))
and `agmodelselect.observability` (the AGXAI recorder) import them.

AGXAI is a required dependency because Feedback Manager 0.4 requires it unconditionally, so it
would be installed in any case. It can become optional only after Feedback Manager moves AGXAI
behind an extra of its own.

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
