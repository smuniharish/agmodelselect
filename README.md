<p align="center">
  <img src="https://raw.githubusercontent.com/smuniharish/agmodelselect/main/docs/assets/logo.svg" alt="AGModelSelect logo" width="96">
</p>

<h1 align="center">AGModelSelect</h1>

<p align="center">
  <a href="https://github.com/smuniharish/agmodelselect/actions/workflows/ci.yml"><img src="https://github.com/smuniharish/agmodelselect/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://agmodelselect.readthedocs.io/"><img src="https://readthedocs.org/projects/agmodelselect/badge/?version=latest" alt="Documentation"></a>
  <a href="https://pypi.org/project/agmodelselect/"><img src="https://img.shields.io/pypi/v/agmodelselect.svg" alt="PyPI"></a>
  <a href="https://pypi.org/project/agmodelselect/"><img src="https://img.shields.io/badge/python-3.12%20%7C%203.13%20%7C%203.14-blue.svg" alt="Python 3.12 | 3.13 | 3.14"></a>
  <img src="https://img.shields.io/badge/coverage-100%25-brightgreen.svg" alt="Coverage 100%">
  <img src="https://img.shields.io/badge/typing-typed-blue.svg" alt="Typed">
  <a href="https://github.com/smuniharish/agmodelselect/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-Apache%202.0-blue.svg" alt="License: Apache 2.0"></a>
</p>

**Explainable model selection for LLM applications. Register the models you already have, pick
the right one for each task under hard constraints, and learn from how earlier runs went. Works
with LangChain, Agno, CrewAI, provider SDKs and custom models.**

An application rarely has just one LLM. A small fast model handles chat, a reasoning model takes
long documents, a self-hosted deployment is the only one allowed to see personal data, and every
one of them has its own context window, price and availability. `agmodelselect` turns that
knowledge into typed profiles, checks every deployment against a task's requirements and your
policies, ranks the ones that qualify, and hands back your original model object with an
explanation of the decision. Your application keeps calling the model; AGModelSelect never
connects to a provider.

<p align="center">
  <img src="https://raw.githubusercontent.com/smuniharish/agmodelselect/main/docs/assets/diagrams/architecture-overview.png" alt="AGModelSelect architecture" width="720">
</p>

## Why AGModelSelect

Model choice usually lives in scattered `if` statements:

- **Limits are checked too late.** A prompt that overflows the context window, or a model that
  lacks a capability, is only discovered when the provider call fails.
- **Policy is implicit.** Which deployments may handle which data, or which are switched off, is
  hard-coded and never explained.
- **Unknowns are guessed.** A missing price or benchmark quietly counts as cheap or good enough.
- **Experience is lost.** A deployment that keeps failing on a task is chosen again next time.

How AGModelSelect addresses each one:

| Problem | What AGModelSelect does |
| --- | --- |
| Limits checked too late | Capabilities, modalities, context, output tokens, generation settings, knowledge cutoff, cost, latency and concurrency are checked against the profile before anything runs |
| Implicit policy | Allow and deny lists, approved versions, data classifications, location rules and custom policies are hard constraints, and every rejection names its reason |
| Guessed unknowns | Unknown, stale or future-dated evidence never satisfies a hard limit, and ranking reports what was missing |
| Lost experience | Reported execution outcomes, stored by [Feedback Manager](https://pypi.org/project/feedback-manager/), rank later selections for the same task and model version |

## Highlights

- **Your model object, untouched.** Register any object by composition or through the optional
  `SelectableLLM` base class. Selection returns the very same object, never a wrapper.
- **Eligibility before ranking.** Hard constraints decide who qualifies; quality, cost, latency
  and history only order the qualified. Nothing learned can make an excluded model eligible.
- **Configuration-aware.** Profiles record the provider, description, knowledge cutoff, declared
  benchmarks, and the generation settings each client sends: reasoning effort, thinking budget,
  temperature, top-p, top-k, penalties, and seed. A reproducible extraction task and a deep
  analysis task land on differently configured deployments.
- **Explainable and deterministic.** Each result lists ranked candidates with score
  contributions, rejected candidates with reasons, and what was unknown. The same request and
  evidence always give the same answer.
- **Evidence with freshness.** Record availability, benchmarks and performance observations with
  timestamps and sources, set maximum ages, and admit only trusted evidence.
- **Learns from outcomes.** Report how each run went; history is scoped to the tenant, task, and
  exact model version, weighted by confidence, and ignored until there is enough of it. Missing
  history is unknown, never a poor score.
- **AGXAI observability.** Record every decision, its evidence and its alternatives with
  [AGXAI](https://pypi.org/project/agxai/) without changing the result.
- **Small and typed.** One validated request object per operation, Pydantic v2 contracts, in
  memory by default, tested on Python 3.12 to 3.14 with 100% statement and branch coverage.

## Installation

```bash
pip install agmodelselect
```

Feedback Manager and AGXAI are installed with it; no provider SDK or agent framework is.

## Quickstart

Two deployments are registered; the task needs reasoning and a 20,000-token prompt:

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

fast_llm, reasoning_llm = object(), object()  # Your existing models or clients.

runtime = AGModelSelect()
runtime.register(
    ModelRegistrationRequest(
        profile=LLMProfile(
            model_id="fast", name="Fast", context_window=8_000, max_output_tokens=2_000
        ),
        model=fast_llm,
    )
)
runtime.register(
    ModelRegistrationRequest(
        profile=LLMProfile(
            model_id="reasoner",
            name="Reasoner",
            context_window=128_000,
            max_output_tokens=8_000,
            capabilities=(Capability(id="reasoning"),),
        ),
        model=reasoning_llm,
    )
)

decision = runtime.select(
    ModelSelectionRequest(
        task="contract-review",
        requirements=LLMRequirements(
            capabilities=frozenset({"reasoning"}),
            tokens=TokenEstimate(input_tokens=20_000, output_tokens=1_000),
        ),
    )
)

assert decision.selected is not None
assert decision.selected.model is reasoning_llm  # The original object, never a wrapper.
print("selected:", decision.selected.key.id)
for rejected in decision.rejected:
    print("rejected:", rejected.key.id, [reason.code.value for reason in rejected.rejections])
```

Output:

```text
selected: reasoner
rejected: fast ['missing_capability', 'metric_limit']
```

Call `decision.selected.model` exactly as you did before. The
[quickstart](https://agmodelselect.readthedocs.io/en/latest/getting-started/quickstart/) walks
through it step by step.

### Learn from outcomes

After running the selected model, report what happened. Later selections for the same task can
rank by that history:

```python
from agmodelselect import (
    FeedbackHistoryRequest,
    HistoricalFeedback,
    OutcomeReportRequest,
)

await runtime.report_outcome(
    OutcomeReportRequest(
        key=decision.selected.key,
        task="contract-review",
        outcome="success",
        quality=0.9,
        observed_at=finished_at,
    )
)

history = await runtime.load_history(FeedbackHistoryRequest(task="contract-review"))
decision = runtime.select(
    ModelSelectionRequest(task="contract-review", history=HistoricalFeedback(history=history))
)
```

See [outcome feedback](https://agmodelselect.readthedocs.io/en/latest/guide/feedback/) for
confidence, freshness, model versions, idempotency, tenancy, record integrity, history limits
and cold start.

### Learn with LearnWeave (opt-in)

Subscribe Feedback Manager's LearnWeave bridge with the resolver and mapper from
`agmodelselect.learning.outcome_learning` to turn outcomes into task-scoped LearnWeave
experiences, and read reviewed knowledge per deployment with Feedback Manager's
`LearnedKnowledgeReader`. It is never automatic, and nothing learned changes selection; see
[learning with LearnWeave](https://agmodelselect.readthedocs.io/en/latest/guide/feedback/#learning-with-learnweave).

### Record decisions with AGXAI

Record a finished decision in an active AGXAI run:

```python
from agmodelselect.observability import AGXAISelectionRecorder, SelectionTraceRequest

with xai_runtime.activate_run(run):
    await AGXAISelectionRecorder(xai_runtime).record(SelectionTraceRequest(result=decision))
```

## Examples

Complete programs in [`examples/`](https://github.com/smuniharish/agmodelselect/tree/main/examples),
each exercised by the test suite:

- [Quickstart](https://github.com/smuniharish/agmodelselect/blob/main/examples/quickstart.py):
  select under capability and context constraints.
- [Model references](https://github.com/smuniharish/agmodelselect/blob/main/examples/model_references.py):
  register LangChain-like, Agno-like, CrewAI-like and custom objects.
- [Outcome feedback](https://github.com/smuniharish/agmodelselect/blob/main/examples/outcome_feedback.py):
  report outcomes and watch the next ranking change.

## Documentation

Full documentation: **[agmodelselect.readthedocs.io](https://agmodelselect.readthedocs.io/)**

- [Getting started](https://agmodelselect.readthedocs.io/en/latest/getting-started/)
- [User guide](https://agmodelselect.readthedocs.io/en/latest/guide/)
- [Architecture](https://agmodelselect.readthedocs.io/en/latest/architecture/)
- [API reference](https://agmodelselect.readthedocs.io/en/latest/api/)

Two [Agent Skills](https://agmodelselect.readthedocs.io/en/latest/agent-skills/) teach coding
agents such as Claude Code, Codex, Cursor and GitHub Copilot to use AGModelSelect correctly.
The `agmodelselect` skill adds selection to your application, and `agmodelselect-extend` writes
profile integrations, evidence sources and custom policies:

```bash
npx skills add smuniharish/agmodelselect
```

AGModelSelect follows semantic versioning. Changes are listed in the
[changelog](https://github.com/smuniharish/agmodelselect/blob/main/CHANGELOG.md).

## Contributing

Contributions are welcome. See
[CONTRIBUTING.md](https://github.com/smuniharish/agmodelselect/blob/main/CONTRIBUTING.md) for the
development setup and checks,
[CODE_OF_CONDUCT.md](https://github.com/smuniharish/agmodelselect/blob/main/CODE_OF_CONDUCT.md)
for community standards, and
[SECURITY.md](https://github.com/smuniharish/agmodelselect/blob/main/SECURITY.md) to report a
vulnerability.

## License

Apache License 2.0. See [LICENSE](https://github.com/smuniharish/agmodelselect/blob/main/LICENSE).
