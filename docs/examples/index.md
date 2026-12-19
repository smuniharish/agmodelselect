# Examples

Every example runs offline from a checkout. The core examples are executed by
the test suite.

| Example | Shows | Run |
| --- | --- | --- |
| [`quickstart.py`](https://github.com/smuniharish/agmodelselect/blob/main/examples/quickstart.py) | Hard limits, rejections, selection, and plan execution | `uv run python examples/quickstart.py` |
| [`local_models.py`](https://github.com/smuniharish/agmodelselect/blob/main/examples/local_models.py) | A custom language model, embedding model, and reranker | `uv run python examples/local_models.py` |
| [`persistent_registry.py`](https://github.com/smuniharish/agmodelselect/blob/main/examples/persistent_registry.py) | A SQLite store across a restart, and reattachment | `uv run python examples/persistent_registry.py` |
| [`optional_models.py`](https://github.com/smuniharish/agmodelselect/blob/main/examples/optional_models.py) | LangChain and Agno bridges | See [Integrations](../integrations/index.md#run-the-examples-offline) |

## Language, embedding, and reranking models

Three plain Python classes, one per category, registered by their native
method and executed:

<!-- fmt: off -->
```python
--8<-- "examples/local_models.py"
```
<!-- fmt: on -->

## Persistent registry

A SQLite store keeps the descriptor across a restart; the live model is
reattached from trusted application code:

<!-- fmt: off -->
```python
--8<-- "examples/persistent_registry.py"
```
<!-- fmt: on -->

## Framework bridges

<!-- fmt: off -->
```python
--8<-- "examples/optional_models.py"
```
<!-- fmt: on -->
