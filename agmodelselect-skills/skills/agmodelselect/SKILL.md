---
name: agmodelselect
description: >-
  Use this skill when adding agmodelselect to a Python LLM application, or when
  working with agmodelselect already in a project: registering language,
  reasoning, embedding, or reranking models; discovering models by capability;
  choosing a model under hard limits on cost, latency, quality, or memory;
  ranking with best_quality, lowest_cost, lowest_latency, balanced,
  capability_first, or weighted strategies; explaining why a model was chosen
  or rejected; planning fallbacks; and executing the selected model sync,
  async, or streaming. Covers LangChain, Agno, OpenAI, plain Python models,
  and the AGXAI ecosystem integrations. Also use it when selection returns nothing, picks an unexpected model,
  or execution fails. Do not use it to write a new framework adapter, a durable
  metadata store, a metric evaluator, or an event sink (use
  agmodelselect-extend), to benchmark or fine-tune models, or to call a
  provider SDK with no model selection.
license: Apache-2.0
compatibility: >-
  Python 3.12–3.14. Installs agmodelselect 0.1.x and its required ecosystem
  dependencies; optional framework adapters need the langchain, agno, or openai extra. scripts/verify_setup.py runs
  offline in the project's Python environment.
metadata:
  version: "0.1.0.dev0"
  documentation: "https://agmodelselect.readthedocs.io"
---

# agmodelselect

agmodelselect keeps a registry of LLM-stack models, filters them by
capability and hard constraints, ranks the eligible ones under an explicit
policy, and explains the decision. Selection never runs a model. The
application inspects the decision and then executes the selected model or
its revision-bound plan through one explicit call.

## Workflow

Copy this checklist and keep it current:

```text
- [ ] 1. verify_setup.py passes
- [ ] 2. One ModelRuntime per application boundary
- [ ] 3. Every model registered with a descriptor and honest evidence
- [ ] 4. Hard constraints separated from soft preferences
- [ ] 5. Decision inspected before execution; fallback only when authorized
- [ ] 6. Selection-policy tests, project tests, and verify_setup.py pass
```

1. From the project's Python environment, run this skill's setup check:
   `python scripts/verify_setup.py`. Fix every `FAIL` line first. Add
   `--json` for one JSON object.
2. Install `agmodelselect` and its required ecosystem dependencies; add an
   extra such as `"agmodelselect[langchain]"` only for a framework adapter. Create one
   `ModelRuntime` and pass it where models are chosen. Every operation takes
   exactly one request object.
3. Register each model with a `ModelDescriptor`. Pass a native object
   (`generate`, `embed`, or `rerank`), an `ExecutionBinding`, or an adapter's
   binding. Record metrics only from a real source, labelled `declared`,
   `estimated`, or `measured`:

   ```python
   from agmodelselect import (
       Capability,
       Category,
       EvaluationMetric,
       EvidenceSource,
       Metric,
       ModelDescriptor,
       ModelKey,
       ModelRegistrationRequest,
       ModelRuntime,
       StandardCapability,
   )

   runtime = ModelRuntime()
   runtime.register(
       ModelRegistrationRequest(
           descriptor=ModelDescriptor(
               key=ModelKey(id="support-small", version="2026-01"),
               name="Support small",
               category=Category.LANGUAGE,
               capabilities=(Capability(id=StandardCapability.GENERATE_TEXT),),
               metrics=(
                   EvaluationMetric(metric=Metric.COST, value=0.0004, source=EvidenceSource.DECLARED),
                   EvaluationMetric(metric=Metric.QUALITY, value=0.71, source=EvidenceSource.MEASURED),
               ),
           ),
           model=small_model,
       )
   )
   ```

4. Select with mandatory limits in `HardConstraints` and ranking intent in
   `SelectionPolicy`. Unknown metrics never satisfy a hard limit:

   ```python
   decision = runtime.select(
       ModelSelectionRequest(
           requirements=ModelRequirements(
               filters=ModelFilter(
                   categories=frozenset({Category.LANGUAGE}),
                   capabilities=CapabilityRequirements(required=frozenset({"text.generate"})),
               ),
               constraints=HardConstraints(max_cost=0.002, require_execution=True),
           ),
           policy=SelectionPolicy(strategy=Strategy.QUALITY),
           fallback=FallbackPolicy(max_alternatives=1),
       )
   )
   ```

   `Strategy` members are `QUALITY`, `COST`, `LATENCY`, `BALANCED`,
   `CAPABILITY`, and `WEIGHTED`; their values are the strategy names above.
5. Inspect `decision.selected`, `decision.rejected`, and
   `decision.explanation`. If `selected` is `None`, report the rejection
   reasons; never fall back to an unlisted model. Then execute explicitly:

   ```python
   result = runtime.execute(
       ModelExecutionRequest(
           plan=decision.plan,
           input=LanguageInput(prompt=question),
           options=ExecutionOptions(idempotent=True, allow_fallback=True, timeout=30),
       )
   )
   if result.error is not None:
       ...  # result.error.code is a stable ErrorCode
   ```

   Use `await runtime.aexecute(...)` inside an event loop, and
   `runtime.astream(ModelStreamRequest(...))` for a binding with a
   `streamer`.
6. Copy `assets/test_selection_policy.py` into the project's tests, point
   `build_runtime` and `selection_request` at the project's code, and run
   it. Run the project's tests, then `python scripts/verify_setup.py`
   again. Do not report the task done until this second run passes.

## Read more only when needed

| Task | Read |
| --- | --- |
| Strategies, weights, missing metrics, evidence precedence, rejections | [references/selection.md](references/selection.md) |
| Sync, async, streaming, timeouts, retries, fallback plans | [references/execution.md](references/execution.md) |
| Ecosystem integrations and LangChain, Agno, and OpenAI adapters | [references/integrations.md](references/integrations.md) |
| Lifecycle states, health probes, restarts and reattachment | [references/lifecycle.md](references/lifecycle.md) |
| Exact operations, request types, and fields | [references/API.md](references/API.md) |
| An error, an empty selection, or an unexpected model | [references/TROUBLESHOOTING.md](references/TROUBLESHOOTING.md) |

## Rules

- **Never invent evidence.** Leave a metric out when there is no real
  source; unknown stays unknown and is never zero.
- **Hard constraints are not preferences.** Never loosen a limit, or move it
  into weights, to make a selection succeed.
- **Selection decides, execution acts.** Never execute inside a selection
  step, and never execute a model the decision rejected.
- **Retries and fallback need idempotency.** Set `idempotent=True` only for
  requests that are safe to repeat.
- **Keep secrets out of descriptors.** Credentials belong to the provider
  client; metadata keys such as `api_key` or `password` are rejected.

## Gotchas

- `ModelKey(id="m")` targets only the unversioned record; there is no
  implicit latest version.
- Registration with a live model or binding starts at `validated`, not
  healthy. `require_healthy=True` needs an explicit `available` state.
- `require_execution=True` excludes catalog-only and streaming-only models.
- A plan is bound to registry revisions. After `update`, the old plan's
  targets fail with `conflict`; select again.
- `execute` raises `invalid_contract` inside a running event loop; use
  `aexecute` there.
- `decision.plan` is `None` when the winner has no execution attached; use
  `ModelExecutionRequest(key=...)` or select with `require_execution=True`.
- A selection score is relative to that candidate set and policy. Do not
  compare scores across requests.
- Ordinary exceptions and timeouts are terminal. Only `RetryableModelError`,
  `busy`, or unavailable targets advance to a planned alternative.
