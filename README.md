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

## Downloads

<p>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2Bsum%2528count%2529%2Bv%2BFROM%2Bpypi.pypi_downloads_per_day%2BWHERE%2Bproject%253D%2527agmodelselect%2527%2BFORMAT%2BJSON&query=%24.data%5B0%5D.v&label=downloads&color=blue&cacheSeconds=3600" alt="Total downloads"></a>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2Bsum%2528count%2529%2Bv%2BFROM%2Bpypi.pypi_downloads_per_day%2BWHERE%2Bproject%253D%2527agmodelselect%2527%2BAND%2Bdate%2B%253E%253D%2BtoStartOfWeek%2528today%2528%2529%252C%2B1%2529%2BFORMAT%2BJSON&query=%24.data%5B0%5D.v&label=this+week&color=blue&cacheSeconds=3600" alt="Downloads this week"></a>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2Bsum%2528count%2529%2Bv%2BFROM%2Bpypi.pypi_downloads_per_day%2BWHERE%2Bproject%253D%2527agmodelselect%2527%2BAND%2Bdate%2B%253E%253D%2BtoStartOfMonth%2528today%2528%2529%2529%2BFORMAT%2BJSON&query=%24.data%5B0%5D.v&label=this+month&color=blue&cacheSeconds=3600" alt="Downloads this month"></a>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2Bsum%2528count%2529%2Bv%2BFROM%2Bpypi.pypi_downloads_per_day%2BWHERE%2Bproject%253D%2527agmodelselect%2527%2BAND%2Bdate%2B%253E%253D%2BtoStartOfYear%2528today%2528%2529%2529%2BFORMAT%2BJSON&query=%24.data%5B0%5D.v&label=this+year&color=blue&cacheSeconds=3600" alt="Downloads this year"></a>
</p>
<p>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2BarrayStringConcat%2528groupArray%2528concat%2528toString%2528y%2529%252C%2B%2527%253A%2B%2527%252C%2BtoString%2528c%2529%2529%2529%252C%2B%2527%2B%257C%2B%2527%2529%2Bv%2BFROM%2B%2528SELECT%2BtoYear%2528date%2529%2By%252C%2Bsum%2528count%2529%2Bc%2BFROM%2Bpypi.pypi_downloads_per_day%2BWHERE%2Bproject%253D%2527agmodelselect%2527%2BGROUP%2BBY%2By%2BORDER%2BBY%2By%2529%2BFORMAT%2BJSON&query=%24.data%5B0%5D.v&label=by+year&color=blue&cacheSeconds=3600" alt="Downloads by year"></a>
</p>
<p>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img class="off-glb" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2520arrayStringConcat(groupArray(concat(country_code%252C%2520'%2520'%252C%2520toString(c)))%252C%2520'%2520%257C%2520')%2520v%2520FROM%2520(SELECT%2520country_code%252C%2520sum(count)%2520c%2520FROM%2520pypi.pypi_downloads_per_day_by_version_by_country%2520WHERE%2520project%253D'agmodelselect'%2520AND%2520country_code%2520LIKE%2520'A%2525'%2520GROUP%2520BY%2520country_code%2520ORDER%2520BY%2520c%2520DESC)%2520FORMAT%2520JSON&query=%24.data%5B0%5D.v&label=countries%20A&color=blue&cacheSeconds=3600" alt="Downloads from countries A"></a>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img class="off-glb" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2520arrayStringConcat(groupArray(concat(country_code%252C%2520'%2520'%252C%2520toString(c)))%252C%2520'%2520%257C%2520')%2520v%2520FROM%2520(SELECT%2520country_code%252C%2520sum(count)%2520c%2520FROM%2520pypi.pypi_downloads_per_day_by_version_by_country%2520WHERE%2520project%253D'agmodelselect'%2520AND%2520country_code%2520LIKE%2520'B%2525'%2520GROUP%2520BY%2520country_code%2520ORDER%2520BY%2520c%2520DESC)%2520FORMAT%2520JSON&query=%24.data%5B0%5D.v&label=countries%20B&color=blue&cacheSeconds=3600" alt="Downloads from countries B"></a>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img class="off-glb" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2520arrayStringConcat(groupArray(concat(country_code%252C%2520'%2520'%252C%2520toString(c)))%252C%2520'%2520%257C%2520')%2520v%2520FROM%2520(SELECT%2520country_code%252C%2520sum(count)%2520c%2520FROM%2520pypi.pypi_downloads_per_day_by_version_by_country%2520WHERE%2520project%253D'agmodelselect'%2520AND%2520country_code%2520LIKE%2520'C%2525'%2520GROUP%2520BY%2520country_code%2520ORDER%2520BY%2520c%2520DESC)%2520FORMAT%2520JSON&query=%24.data%5B0%5D.v&label=countries%20C&color=blue&cacheSeconds=3600" alt="Downloads from countries C"></a>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img class="off-glb" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2520arrayStringConcat(groupArray(concat(country_code%252C%2520'%2520'%252C%2520toString(c)))%252C%2520'%2520%257C%2520')%2520v%2520FROM%2520(SELECT%2520country_code%252C%2520sum(count)%2520c%2520FROM%2520pypi.pypi_downloads_per_day_by_version_by_country%2520WHERE%2520project%253D'agmodelselect'%2520AND%2520country_code%2520LIKE%2520'D%2525'%2520GROUP%2520BY%2520country_code%2520ORDER%2520BY%2520c%2520DESC)%2520FORMAT%2520JSON&query=%24.data%5B0%5D.v&label=countries%20D&color=blue&cacheSeconds=3600" alt="Downloads from countries D"></a>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img class="off-glb" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2520arrayStringConcat(groupArray(concat(country_code%252C%2520'%2520'%252C%2520toString(c)))%252C%2520'%2520%257C%2520')%2520v%2520FROM%2520(SELECT%2520country_code%252C%2520sum(count)%2520c%2520FROM%2520pypi.pypi_downloads_per_day_by_version_by_country%2520WHERE%2520project%253D'agmodelselect'%2520AND%2520country_code%2520LIKE%2520'E%2525'%2520GROUP%2520BY%2520country_code%2520ORDER%2520BY%2520c%2520DESC)%2520FORMAT%2520JSON&query=%24.data%5B0%5D.v&label=countries%20E&color=blue&cacheSeconds=3600" alt="Downloads from countries E"></a>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img class="off-glb" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2520arrayStringConcat(groupArray(concat(country_code%252C%2520'%2520'%252C%2520toString(c)))%252C%2520'%2520%257C%2520')%2520v%2520FROM%2520(SELECT%2520country_code%252C%2520sum(count)%2520c%2520FROM%2520pypi.pypi_downloads_per_day_by_version_by_country%2520WHERE%2520project%253D'agmodelselect'%2520AND%2520country_code%2520LIKE%2520'F%2525'%2520GROUP%2520BY%2520country_code%2520ORDER%2520BY%2520c%2520DESC)%2520FORMAT%2520JSON&query=%24.data%5B0%5D.v&label=countries%20F&color=blue&cacheSeconds=3600" alt="Downloads from countries F"></a>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img class="off-glb" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2520arrayStringConcat(groupArray(concat(country_code%252C%2520'%2520'%252C%2520toString(c)))%252C%2520'%2520%257C%2520')%2520v%2520FROM%2520(SELECT%2520country_code%252C%2520sum(count)%2520c%2520FROM%2520pypi.pypi_downloads_per_day_by_version_by_country%2520WHERE%2520project%253D'agmodelselect'%2520AND%2520country_code%2520LIKE%2520'G%2525'%2520GROUP%2520BY%2520country_code%2520ORDER%2520BY%2520c%2520DESC)%2520FORMAT%2520JSON&query=%24.data%5B0%5D.v&label=countries%20G&color=blue&cacheSeconds=3600" alt="Downloads from countries G"></a>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img class="off-glb" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2520arrayStringConcat(groupArray(concat(country_code%252C%2520'%2520'%252C%2520toString(c)))%252C%2520'%2520%257C%2520')%2520v%2520FROM%2520(SELECT%2520country_code%252C%2520sum(count)%2520c%2520FROM%2520pypi.pypi_downloads_per_day_by_version_by_country%2520WHERE%2520project%253D'agmodelselect'%2520AND%2520country_code%2520LIKE%2520'H%2525'%2520GROUP%2520BY%2520country_code%2520ORDER%2520BY%2520c%2520DESC)%2520FORMAT%2520JSON&query=%24.data%5B0%5D.v&label=countries%20H&color=blue&cacheSeconds=3600" alt="Downloads from countries H"></a>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img class="off-glb" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2520arrayStringConcat(groupArray(concat(country_code%252C%2520'%2520'%252C%2520toString(c)))%252C%2520'%2520%257C%2520')%2520v%2520FROM%2520(SELECT%2520country_code%252C%2520sum(count)%2520c%2520FROM%2520pypi.pypi_downloads_per_day_by_version_by_country%2520WHERE%2520project%253D'agmodelselect'%2520AND%2520country_code%2520LIKE%2520'I%2525'%2520GROUP%2520BY%2520country_code%2520ORDER%2520BY%2520c%2520DESC)%2520FORMAT%2520JSON&query=%24.data%5B0%5D.v&label=countries%20I&color=blue&cacheSeconds=3600" alt="Downloads from countries I"></a>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img class="off-glb" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2520arrayStringConcat(groupArray(concat(country_code%252C%2520'%2520'%252C%2520toString(c)))%252C%2520'%2520%257C%2520')%2520v%2520FROM%2520(SELECT%2520country_code%252C%2520sum(count)%2520c%2520FROM%2520pypi.pypi_downloads_per_day_by_version_by_country%2520WHERE%2520project%253D'agmodelselect'%2520AND%2520country_code%2520LIKE%2520'J%2525'%2520GROUP%2520BY%2520country_code%2520ORDER%2520BY%2520c%2520DESC)%2520FORMAT%2520JSON&query=%24.data%5B0%5D.v&label=countries%20J&color=blue&cacheSeconds=3600" alt="Downloads from countries J"></a>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img class="off-glb" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2520arrayStringConcat(groupArray(concat(country_code%252C%2520'%2520'%252C%2520toString(c)))%252C%2520'%2520%257C%2520')%2520v%2520FROM%2520(SELECT%2520country_code%252C%2520sum(count)%2520c%2520FROM%2520pypi.pypi_downloads_per_day_by_version_by_country%2520WHERE%2520project%253D'agmodelselect'%2520AND%2520country_code%2520LIKE%2520'K%2525'%2520GROUP%2520BY%2520country_code%2520ORDER%2520BY%2520c%2520DESC)%2520FORMAT%2520JSON&query=%24.data%5B0%5D.v&label=countries%20K&color=blue&cacheSeconds=3600" alt="Downloads from countries K"></a>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img class="off-glb" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2520arrayStringConcat(groupArray(concat(country_code%252C%2520'%2520'%252C%2520toString(c)))%252C%2520'%2520%257C%2520')%2520v%2520FROM%2520(SELECT%2520country_code%252C%2520sum(count)%2520c%2520FROM%2520pypi.pypi_downloads_per_day_by_version_by_country%2520WHERE%2520project%253D'agmodelselect'%2520AND%2520country_code%2520LIKE%2520'L%2525'%2520GROUP%2520BY%2520country_code%2520ORDER%2520BY%2520c%2520DESC)%2520FORMAT%2520JSON&query=%24.data%5B0%5D.v&label=countries%20L&color=blue&cacheSeconds=3600" alt="Downloads from countries L"></a>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img class="off-glb" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2520arrayStringConcat(groupArray(concat(country_code%252C%2520'%2520'%252C%2520toString(c)))%252C%2520'%2520%257C%2520')%2520v%2520FROM%2520(SELECT%2520country_code%252C%2520sum(count)%2520c%2520FROM%2520pypi.pypi_downloads_per_day_by_version_by_country%2520WHERE%2520project%253D'agmodelselect'%2520AND%2520country_code%2520LIKE%2520'M%2525'%2520GROUP%2520BY%2520country_code%2520ORDER%2520BY%2520c%2520DESC)%2520FORMAT%2520JSON&query=%24.data%5B0%5D.v&label=countries%20M&color=blue&cacheSeconds=3600" alt="Downloads from countries M"></a>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img class="off-glb" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2520arrayStringConcat(groupArray(concat(country_code%252C%2520'%2520'%252C%2520toString(c)))%252C%2520'%2520%257C%2520')%2520v%2520FROM%2520(SELECT%2520country_code%252C%2520sum(count)%2520c%2520FROM%2520pypi.pypi_downloads_per_day_by_version_by_country%2520WHERE%2520project%253D'agmodelselect'%2520AND%2520country_code%2520LIKE%2520'N%2525'%2520GROUP%2520BY%2520country_code%2520ORDER%2520BY%2520c%2520DESC)%2520FORMAT%2520JSON&query=%24.data%5B0%5D.v&label=countries%20N&color=blue&cacheSeconds=3600" alt="Downloads from countries N"></a>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img class="off-glb" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2520arrayStringConcat(groupArray(concat(country_code%252C%2520'%2520'%252C%2520toString(c)))%252C%2520'%2520%257C%2520')%2520v%2520FROM%2520(SELECT%2520country_code%252C%2520sum(count)%2520c%2520FROM%2520pypi.pypi_downloads_per_day_by_version_by_country%2520WHERE%2520project%253D'agmodelselect'%2520AND%2520country_code%2520LIKE%2520'P%2525'%2520GROUP%2520BY%2520country_code%2520ORDER%2520BY%2520c%2520DESC)%2520FORMAT%2520JSON&query=%24.data%5B0%5D.v&label=countries%20P&color=blue&cacheSeconds=3600" alt="Downloads from countries P"></a>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img class="off-glb" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2520arrayStringConcat(groupArray(concat(country_code%252C%2520'%2520'%252C%2520toString(c)))%252C%2520'%2520%257C%2520')%2520v%2520FROM%2520(SELECT%2520country_code%252C%2520sum(count)%2520c%2520FROM%2520pypi.pypi_downloads_per_day_by_version_by_country%2520WHERE%2520project%253D'agmodelselect'%2520AND%2520country_code%2520LIKE%2520'R%2525'%2520GROUP%2520BY%2520country_code%2520ORDER%2520BY%2520c%2520DESC)%2520FORMAT%2520JSON&query=%24.data%5B0%5D.v&label=countries%20R&color=blue&cacheSeconds=3600" alt="Downloads from countries R"></a>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img class="off-glb" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2520arrayStringConcat(groupArray(concat(country_code%252C%2520'%2520'%252C%2520toString(c)))%252C%2520'%2520%257C%2520')%2520v%2520FROM%2520(SELECT%2520country_code%252C%2520sum(count)%2520c%2520FROM%2520pypi.pypi_downloads_per_day_by_version_by_country%2520WHERE%2520project%253D'agmodelselect'%2520AND%2520country_code%2520LIKE%2520'S%2525'%2520GROUP%2520BY%2520country_code%2520ORDER%2520BY%2520c%2520DESC)%2520FORMAT%2520JSON&query=%24.data%5B0%5D.v&label=countries%20S&color=blue&cacheSeconds=3600" alt="Downloads from countries S"></a>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img class="off-glb" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2520arrayStringConcat(groupArray(concat(country_code%252C%2520'%2520'%252C%2520toString(c)))%252C%2520'%2520%257C%2520')%2520v%2520FROM%2520(SELECT%2520country_code%252C%2520sum(count)%2520c%2520FROM%2520pypi.pypi_downloads_per_day_by_version_by_country%2520WHERE%2520project%253D'agmodelselect'%2520AND%2520country_code%2520LIKE%2520'T%2525'%2520GROUP%2520BY%2520country_code%2520ORDER%2520BY%2520c%2520DESC)%2520FORMAT%2520JSON&query=%24.data%5B0%5D.v&label=countries%20T&color=blue&cacheSeconds=3600" alt="Downloads from countries T"></a>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img class="off-glb" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2520arrayStringConcat(groupArray(concat(country_code%252C%2520'%2520'%252C%2520toString(c)))%252C%2520'%2520%257C%2520')%2520v%2520FROM%2520(SELECT%2520country_code%252C%2520sum(count)%2520c%2520FROM%2520pypi.pypi_downloads_per_day_by_version_by_country%2520WHERE%2520project%253D'agmodelselect'%2520AND%2520country_code%2520LIKE%2520'U%2525'%2520GROUP%2520BY%2520country_code%2520ORDER%2520BY%2520c%2520DESC)%2520FORMAT%2520JSON&query=%24.data%5B0%5D.v&label=countries%20U&color=blue&cacheSeconds=3600" alt="Downloads from countries U"></a>
  <a href="https://clickpy.clickhouse.com/dashboard/agmodelselect"><img class="off-glb" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsql-clickhouse.clickhouse.com%2F%3Fuser%3Ddemo%26query%3DSELECT%2520arrayStringConcat(groupArray(concat(country_code%252C%2520'%2520'%252C%2520toString(c)))%252C%2520'%2520%257C%2520')%2520v%2520FROM%2520(SELECT%2520country_code%252C%2520sum(count)%2520c%2520FROM%2520pypi.pypi_downloads_per_day_by_version_by_country%2520WHERE%2520project%253D'agmodelselect'%2520AND%2520country_code%2520LIKE%2520'V%2525'%2520GROUP%2520BY%2520country_code%2520ORDER%2520BY%2520c%2520DESC)%2520FORMAT%2520JSON&query=%24.data%5B0%5D.v&label=countries%20V&color=blue&cacheSeconds=3600" alt="Downloads from countries V"></a>
</p>

The counts come from the public ClickHouse PyPI dataset, which refreshes daily
and may be about a day behind. Shields caches badge images for up to an hour;
GitHub may cache them longer. Weeks start on Monday (UTC). For interactive
charts, visit the [ClickPy dashboard](https://clickpy.clickhouse.com/dashboard/agmodelselect).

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
