# Examples

Run the examples from the repository:

```bash
uv run python examples/quickstart.py
uv run python examples/model_references.py
uv run python examples/outcome_feedback.py
```

The first selects a model by capabilities and token limits. The second registers mock
LangChain-like, Agno-like, CrewAI-like, and custom objects, covering both composition and the ABC.
The third reports outcomes after a selection and shows recorded failures changing the next
ranking. Each example checks the returned reference without invoking it.
