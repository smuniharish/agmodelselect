# Integrations

AGXAI, feedback-manager, Resourcera, and Sufficiency Engine are required
dependencies. Their adapters are explicit; none runs as a hidden side effect
of `ModelRuntime.select`.

## Ecosystem adapters

| Package | Adapter | Purpose |
| --- | --- | --- |
| AGXAI | `record_selection(AgxaiSelectionAuditRequest(runtime=..., selection=...))` | Record candidate evidence, the selection decision, IDs, and a deterministic explanation; does not record model inputs or outputs |
| feedback-manager | `FeedbackQualityEvaluator` | Submit normalized model-quality ratings, then load resolved ratings as measured quality evidence with `refresh(FeedbackRefreshRequest(...))` |
| Resourcera | `execute_with_resources(ResourceExecutionRequest(...))` | Acquire an admission lease before `ModelRuntime.aexecute`; caller owns manager lifecycle |
| Sufficiency Engine | `assess_task_readiness(TaskReadinessRequest(...))` | Check whether a task has enough information before the application proceeds; does not select or execute |

Use `FeedbackQualityEvaluator` as `RuntimeConfig(evaluator=...)`. Ratings
contribute only after feedback-manager marks them `RESOLVED` and the evaluator
refreshes its snapshot. Configure Sufficiency Engine with the application's
model callback; preview assessments do not ask questions.

## Optional framework bridges

Adapters in `agmodelselect.integrations` turn a framework object into an
`ExecutionBinding`. Pass that binding to registration; framework types never
appear in descriptors or execution requests.

| Extra | Adapter | Supported boundary |
| --- | --- | --- |
| `langchain` | `langchain_chat(AdapterRequest(model=...))` | `invoke` / `ainvoke` with a prompt string; string `content` |
| `langchain` | `langchain_embeddings(AdapterRequest(model=...))` | `embed_documents` / `aembed_documents`; not `embed_query` |
| `agno` | `agno_agent(AdapterRequest(model=...))` | `Agent.run` / `arun`, non-streaming, string `content` |
| `openai` | `openai_responses(OpenAIResponsesRequest(model="...", client=..., async_client=...))` | `responses.create(model=..., input=prompt)`; `output_text` |

- Each bridge checks that the object has the expected methods and raises
  `AGModelSelectError` with `invalid_contract` otherwise.
- Agno agents need their own provider SDK installed separately.
- The application owns the client: authentication, telemetry, retries, and
  lifetime.

Bridges do not translate tools, message histories, structured output, or
framework streaming. For those, write an `ExecutionBinding` by hand, or use
the agmodelselect-extend skill to build a reusable adapter.
