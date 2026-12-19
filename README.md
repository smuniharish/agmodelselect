<p align="center">
  <img src="https://raw.githubusercontent.com/smuniharish/agmodelselect/main/docs/assets/logo.svg" alt="AGModelSelect logo" width="96">
</p>

<h1 align="center">AGModelSelect</h1>

<p align="center">
  <a href="https://github.com/smuniharish/agmodelselect/actions/workflows/ci.yml"><img src="https://github.com/smuniharish/agmodelselect/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://agmodelselect.readthedocs.io/"><img src="https://readthedocs.org/projects/agmodelselect/badge/?version=latest" alt="Documentation"></a>
  <img src="https://img.shields.io/badge/python-3.12%20%7C%203.13%20%7C%203.14-blue.svg" alt="Python 3.12 | 3.13 | 3.14">
  <img src="https://img.shields.io/badge/coverage-100%25-brightgreen.svg" alt="Coverage 100%">
  <img src="https://img.shields.io/badge/typing-typed-blue.svg" alt="Typed">
  <a href="https://github.com/smuniharish/agmodelselect/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-Apache%202.0-blue.svg" alt="License: Apache 2.0"></a>
</p>

**Evidence-based model selection for LLM applications.**

AGModelSelect registers your language, reasoning, embedding, and reranking
models, chooses one under hard limits on cost, latency, quality, or memory,
explains the choice, and executes it only when you ask. Your models stay plain
Python objects. LangChain, Agno, and OpenAI clients connect through optional
extras; AGXAI, feedback-manager, Resourcera, and Sufficiency Engine provide
selection provenance, feedback-based quality evidence, resource admission,
and task-readiness assessment.

<p align="center">
  <img src="https://raw.githubusercontent.com/smuniharish/agmodelselect/main/docs/assets/diagrams/architecture-overview.png" alt="AGModelSelect architecture" width="720">
</p>

## Why AGModelSelect

An application has a cheap model, a strong model, and a new one nobody has
measured. Which one should answer this request? The usual answers fall short:

- **Model choice is hard-coded.** An `if` on the model name spreads through the
  code, and changing a model means changing every call site.
- **Unknown numbers become zero.** A model with no published price looks free,
  and a model with no benchmark looks as good as any other.
- **Limits bend under ranking.** A single weighted score lets a strong model
  exceed the budget it was supposed to respect.
- **Nobody can say why.** The choice leaves no record of which models were
  considered, which were rejected, and on what evidence.
- **Fallback hides failures.** A retry loop silently switches to a model that
  was never approved for the request.

How AGModelSelect addresses each one:

| Problem | What AGModelSelect does |
| --- | --- |
| Hard-coded choice | Models are registered once with a descriptor; callers ask for capabilities and limits, not names |
| Unknown numbers become zero | Every metric is labelled `declared`, `estimated`, or `measured`; a missing value stays unknown, and a policy decides how to rank it |
| Limits bend under ranking | Hard constraints filter before any strategy ranks; a model that violates one is never selected |
| Nobody can say why | The decision lists the selected model, ranked alternatives, and structured rejection reasons with their evidence |
| Fallback hides failures | Selection returns a fixed plan; execution falls back only within that plan, and only when the caller allows it |

## Highlights

- **One request object in, one typed result out.** Register, update,
  unregister, get, list, discover, evaluate, select, execute, stream, check
  health, and change lifecycle state, each with a validated Pydantic contract.
- **Category contracts, not one signature.** Language and reasoning models
  `generate`, embedding models `embed`, and rerankers `rerank`, each with its
  own input and output. Any object with the right method works.
- **Selection never executes.** Six strategies (quality, cost, latency,
  balanced, capability-first, and weighted) rank only eligible models, with
  deterministic tie-breaking.
- **Explicit, bounded execution.** Sync, async, and streaming, with timeouts,
  cancellation, at most five attempts, and retries or fallback only for
  operations you mark idempotent.
- **Metadata and live objects kept apart.** Descriptors are JSON-safe and
  reject credential-like keys; model objects are never stored, and you
  reattach them after a restart.
- **Durable, shareable registries.** Built-in SQLite, PostgreSQL, and Redis
  metadata stores write with atomic revision compare-and-swap, so processes
  sharing a registry never silently overwrite each other.
- **Typed and concurrency-safe.** The package ships type hints; CI tests
  Python 3.12 to 3.14.

## Installation

AGModelSelect is not yet published to PyPI. Install it from GitHub:

```bash
pip install "agmodelselect @ git+https://github.com/smuniharish/agmodelselect.git"
pip install "agmodelselect[langchain] @ git+https://github.com/smuniharish/agmodelselect.git"
```

Optional extras:

| Extra | Adds |
| --- | --- |
| `langchain` | `langchain_chat` and `langchain_embeddings` with LangChain Core 1.x |
| `agno` | `agno_agent` with Agno 3.x |
| `openai` | `openai_responses` with the OpenAI Python SDK 2.x |
| `postgres` | `agmodelselect.stores.postgres` metadata store with psycopg 3 |
| `redis` | `agmodelselect.stores.redis` metadata store with redis-py 8 |

The SQLite metadata store needs no extra.

AGXAI, feedback-manager, Resourcera, and Sufficiency Engine are installed as
required dependencies. See [Integrations](docs/integrations/index.md) for how
their explicit bridges participate in the selection and execution workflow.

## Quickstart

Three language models are registered. One is cheap, one is strong but over
budget, and one has no known cost. Selection keeps the cost limit, rejects the
other two with reasons, and execution runs only the chosen model:

```python
from agmodelselect import (
    Capability,
    CapabilityRequirements,
    Category,
    EvaluationMetric,
    EvidenceSource,
    ExecutionOptions,
    FallbackPolicy,
    HardConstraints,
    LanguageInput,
    LanguageOutput,
    Metric,
    ModelDescriptor,
    ModelExecutionRequest,
    ModelFilter,
    ModelKey,
    ModelRegistrationRequest,
    ModelRequirements,
    ModelRuntime,
    ModelSelectionRequest,
    SelectionPolicy,
    StandardCapability,
    Strategy,
)


class EchoModel:
    """Stands in for a real client; any object with ``generate`` works."""

    def __init__(self, name: str) -> None:
        self.name = name

    def generate(self, request: LanguageInput) -> LanguageOutput:
        return LanguageOutput(category=request.category, text=f"[{self.name}] {request.prompt}")


runtime = ModelRuntime()
for model_id, quality, cost in (
    ("small", 0.71, 0.0004),
    ("large", 0.92, 0.0030),
    ("mystery", 0.99, None),
):
    metrics = [
        EvaluationMetric(metric=Metric.QUALITY, value=quality, source=EvidenceSource.MEASURED)
    ]
    if cost is not None:
        metrics.append(
            EvaluationMetric(metric=Metric.COST, value=cost, source=EvidenceSource.DECLARED)
        )
    runtime.register(
        ModelRegistrationRequest(
            descriptor=ModelDescriptor(
                key=ModelKey(id=model_id),
                name=model_id,
                category=Category.LANGUAGE,
                capabilities=(Capability(id=StandardCapability.GENERATE_TEXT),),
                metrics=tuple(metrics),
            ),
            model=EchoModel(model_id),
        )
    )

decision = runtime.select(
    ModelSelectionRequest(
        requirements=ModelRequirements(
            filters=ModelFilter(
                categories=frozenset({Category.LANGUAGE}),
                capabilities=CapabilityRequirements(
                    required=frozenset({StandardCapability.GENERATE_TEXT.value})
                ),
            ),
            constraints=HardConstraints(max_cost=0.002, require_execution=True),
        ),
        policy=SelectionPolicy(strategy=Strategy.QUALITY),
        fallback=FallbackPolicy(max_alternatives=1),
    )
)
if decision.selected is None or decision.plan is None:
    raise SystemExit(f"No eligible model: {decision.explanation}")
print("selected:", decision.selected.evaluation.model.descriptor.key.id)
for rejected in decision.rejected:
    codes = ", ".join(reason.code.value for reason in rejected.rejections)
    print("rejected:", rejected.model.descriptor.key.id, f"({codes})")

# Inspect the decision, or ask a person to approve it, before this step.
result = runtime.execute(
    ModelExecutionRequest(
        plan=decision.plan,
        input=LanguageInput(prompt="Hello"),
        options=ExecutionOptions(idempotent=True, allow_fallback=True, timeout=30),
    )
)
if not isinstance(result.output, LanguageOutput):
    raise SystemExit(f"Execution failed: {result.error}")
print("output:", result.output.text)
```

```text
selected: small
rejected: large (metric_limit)
rejected: mystery (unknown_metric)
output: [small] Hello
```

`mystery` claims the best quality but has no known cost, so it can't prove it
is within the limit. It is rejected rather than treated as free. Replace
`EchoModel` with a real client, or with an adapter from one of the extras.

Model objects and custom hooks run with the host process's permissions.
AGModelSelect is not a sandbox; see the
[security model](https://github.com/smuniharish/agmodelselect/blob/main/SECURITY.md).

## Benchmarks

Metadata-only descriptors; discovery of a capability present in half the
registry and selection across all of it, with evidence for every entry:

| Entries | Registration total | Discovery median | Selection median |
| ---: | ---: | ---: | ---: |
| 1,000 | 142 ms | 22 ms | 43 ms |
| 10,000 | 1,163 ms | 627 ms | 854 ms |

Measured on one machine; see
[Benchmarks](https://agmodelselect.readthedocs.io/en/latest/benchmarks/) for
the method and how to reproduce.

## Examples

Complete programs in
[`examples/`](https://github.com/smuniharish/agmodelselect/tree/main/examples),
each run offline in CI:

- [Quickstart](https://github.com/smuniharish/agmodelselect/blob/main/examples/quickstart.py):
  hard limits, rejection reasons, and planned fallback.
- [Local models](https://github.com/smuniharish/agmodelselect/blob/main/examples/local_models.py):
  language, embedding, and reranking contracts with plain Python objects.
- [Persistent registry](https://github.com/smuniharish/agmodelselect/blob/main/examples/persistent_registry.py):
  a SQLite store that keeps metadata across a restart, then reattaches the
  model.
- [Framework bridges](https://github.com/smuniharish/agmodelselect/blob/main/examples/optional_models.py):
  LangChain and Agno models behind the same runtime, with no network
  calls.

## Documentation

Full documentation: **[agmodelselect.readthedocs.io](https://agmodelselect.readthedocs.io/)**

- [Getting started](https://agmodelselect.readthedocs.io/en/latest/getting-started/)
- [User guide](https://agmodelselect.readthedocs.io/en/latest/guide/)
- [Integrations](https://agmodelselect.readthedocs.io/en/latest/integrations/)
- [API reference](https://agmodelselect.readthedocs.io/en/latest/api/)

Two [Agent Skills](https://agmodelselect.readthedocs.io/en/latest/agent-skills/)
teach coding agents such as Claude Code, Codex, Cursor, and GitHub Copilot to
use AGModelSelect correctly. `agmodelselect` adds model selection to your
application, and `agmodelselect-extend` writes adapters, stores, evaluators,
and event sinks:

```bash
npx skills add smuniharish/agmodelselect
```

AGModelSelect follows semantic versioning. Until 1.0, minor releases may
change the public API; every change is listed in the
[changelog](https://github.com/smuniharish/agmodelselect/blob/main/CHANGELOG.md).

## Contributing

Contributions are welcome. See
[CONTRIBUTING.md](https://github.com/smuniharish/agmodelselect/blob/main/CONTRIBUTING.md)
for the development setup, checks, and documentation workflow. Report
vulnerabilities privately as described in
[SECURITY.md](https://github.com/smuniharish/agmodelselect/blob/main/SECURITY.md).

## License

Apache License 2.0. See
[LICENSE](https://github.com/smuniharish/agmodelselect/blob/main/LICENSE).
