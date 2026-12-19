# Installation

AGModelSelect is not yet published to PyPI. Install it from the repository:

=== "uv"

    ```bash
    uv add "agmodelselect @ git+https://github.com/smuniharish/agmodelselect"
    ```

=== "pip"

    ```bash
    pip install "agmodelselect @ git+https://github.com/smuniharish/agmodelselect"
    ```

The package requires AGXAI, feedback-manager, Resourcera, Sufficiency Engine,
and Pydantic. These provide selection provenance, feedback-based quality
evidence, resource-aware execution admission, and task-readiness assessment.
They do not require a provider SDK or agent framework.

## Optional extras

Each extra adds one optional backend. Install only the ones your application
uses, for example
`"agmodelselect[langchain] @ git+https://github.com/smuniharish/agmodelselect"`.

| Extra | Installs | Adds |
| --- | --- | --- |
| `langchain` | `langchain-core` | Bridge for chat models and embeddings |
| `agno` | `agno` | Bridge for `Agent.run` / `arun` |
| `openai` | `openai` | Bridge for Responses API clients |
| `postgres` | `psycopg[binary,pool]` | `agmodelselect.stores.postgres` metadata store |
| `redis` | `redis` | `agmodelselect.stores.redis` metadata store |

The SQLite metadata store uses only the standard library and needs no extra.
See [Integrations](../integrations/index.md) for ecosystem workflows and the
compatibility boundary of each optional framework bridge, and
[Persistence](../guide/persistence.md) for the stores.

## From a checkout

```bash
git clone https://github.com/smuniharish/agmodelselect.git
cd agmodelselect
uv sync --locked
uv run python examples/quickstart.py
```

## Check the installation

```bash
python -c "from agmodelselect import ModelListRequest, ModelRuntime; print(ModelRuntime().list(ModelListRequest()).total)"
```

This prints `0`: a new runtime has an empty in-memory registry and needs no
database, network, or configuration.
