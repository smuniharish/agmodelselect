<p align="center">
  <img src="https://raw.githubusercontent.com/smuniharish/agmodelselect/main/docs/assets/logo.svg" alt="AGModelSelect logo" width="96">
</p>

<h1 align="center">AGModelSelect</h1>

<p align="center">
  <a href="https://github.com/smuniharish/agmodelselect/actions/workflows/ci.yml"><img src="https://github.com/smuniharish/agmodelselect/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://agmodelselect.readthedocs.io/"><img src="https://readthedocs.org/projects/agmodelselect/badge/?version=latest" alt="Documentation"></a>
  <img src="https://img.shields.io/badge/python-3.12%20%7C%203.13%20%7C%203.14-blue.svg" alt="Python 3.12 | 3.13 | 3.14">
  <img src="https://img.shields.io/badge/license-Apache%202.0-blue.svg" alt="Apache 2.0">
</p>

**Select the right registered LLM deployment for a task. Keep inference in your application.**

AGModelSelect ranks LLMs under capability, context, cost, latency, and governance constraints. It
returns the original model object, ranked alternatives, and an explanation of what passed, what was
rejected, and what was unknown. Nothing connects to a provider or invokes a model.

![Application and selection library boundary](docs/assets/diagrams/architecture-overview.png)

## Install

Python 3.12–3.14. The direct runtime dependencies are Pydantic and Feedback Manager, which keeps
outcome feedback in memory by default. No provider SDK, external service, or database is required.
To install from the repository:

```bash
uv pip install "agmodelselect @ git+https://github.com/smuniharish/agmodelselect.git"
```

To also record selection decisions with AGXAI, install the `observability` extra:

```bash
uv pip install "agmodelselect[observability] @ git+https://github.com/smuniharish/agmodelselect.git"
```

## Quickstart

```python
from agmodelselect import (
    AGModelSelect,
    Capability,
    LLMProfile,
    LLMRequirements,
    ModelRegistrationRequest,
    ModelSelectionRequest,
    TokenEstimate,
)

runtime = AGModelSelect()
my_llm = object()  # Substitute your existing model or client.
runtime.register(
    ModelRegistrationRequest(
        profile=LLMProfile(
            model_id="reasoner",
            name="Reasoner",
            version="v1",
            deployment="production",
            context_window=32_000,
            max_output_tokens=2_000,
            capabilities=(Capability(id="reasoning"),),
        ),
        model=my_llm,
    )
)
decision = runtime.select(
    ModelSelectionRequest(
        task="planning",
        requirements=LLMRequirements(
            capabilities=frozenset({"reasoning"}),
            tokens=TokenEstimate(input_tokens=2_000, output_tokens=500),
        ),
    )
)
if decision.selected is not None:
    assert decision.selected.model is my_llm
```

Use the [registration guide](docs/guide/registration.md) to implement the optional `SelectableLLM` ABC
or register through composition. See [evaluation](docs/guide/evaluation.md) for token pricing and
context sizing, [evidence ingestion](docs/guide/evidence.md) for application observations, and
[selection](docs/guide/selection.md) for ranking and governance. Report how executions went as
[outcome feedback](docs/guide/feedback.md) so later selections can rank by it. [Runnable examples](examples/README.md)
use LangChain-like, Agno-like, CrewAI-like, and custom models without importing those frameworks.

## 0.2 migration

Replace descriptors with `LLMProfile`, pass the original model on registration, and call it in your
application after selection. Migrate stored metadata and evidence externally, then re-register
deployments. The old execution methods, provider bridges, and built-in persistence are not included.
See the [changelog](CHANGELOG.md) for the full migration boundary.

[Documentation](https://agmodelselect.readthedocs.io/) · [Agent Skills](agmodelselect-skills/README.md) ·
[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)
