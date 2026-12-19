# Installation

Use Python 3.12–3.14. Install from the repository with `uv`, or use pip with the same requirement:

```bash
uv pip install "agmodelselect @ git+https://github.com/smuniharish/agmodelselect.git"
```

The direct runtime dependencies are Pydantic v2 and
[Feedback Manager](../guide/feedback.md), which stores outcome feedback (in memory by default).
Framework or provider packages used by your application are installed and configured by the
application, not by AGModelSelect.

To record selection decisions with AGXAI, add the `observability` extra:

```bash
uv pip install "agmodelselect[observability] @ git+https://github.com/smuniharish/agmodelselect.git"
```

Feedback Manager currently depends on AGXAI, LearnWeave, and RetrievalLoom itself, so they are
installed either way. AGModelSelect does not import them unless you import
`agmodelselect.observability`; the extra declares the AGXAI requirement that module relies on.
