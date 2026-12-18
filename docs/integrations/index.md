# Integrations

AGModelSelect keeps model execution provider-neutral: your Python model
objects implement a category contract or are wrapped in an `ExecutionBinding`.
LangChain, Agno, and OpenAI adapters are optional. Four AGXAI ecosystem
packages are required dependencies and are used through explicit calls; none
of them run as a hidden side effect of `select()`.

![Integration boundary: optional framework adapters and native model objects connect to AGModelSelect; AGXAI, feedback-manager, Resourcera, and Sufficiency Engine provide explicit audit, quality-evidence, resource-admission, and readiness features](../assets/diagrams/integration-boundary.png){ .diagram }

## Required ecosystem integrations

### AGXAI selection provenance

`record_selection` stores the candidate evidence and decision in an
application-owned `XAIRuntime`. It records model keys, eligibility, metrics,
and rejection codes, but not prompts, model inputs, or outputs. The returned
`AgxaiSelectionAudit` includes the run and decision IDs, evidence IDs, and a
deterministic explanation. The caller owns the AGXAI runtime and its lifecycle.

```python
from agxai import XAIRuntime
from agmodelselect.integrations.ecosystem import AgxaiSelectionAuditRequest, record_selection

xai_runtime = XAIRuntime()
try:
    audit = await record_selection(
        AgxaiSelectionAuditRequest(runtime=xai_runtime, selection=runtime.select(request))
    )
    print(audit.explanation.summary)
finally:
    await xai_runtime.close()
```

### feedback-manager quality evidence

`FeedbackQualityEvaluator` implements AGModelSelect's synchronous
`MetricEvaluator`. Submit ratings asynchronously, advance them through the
feedback lifecycle, then explicitly refresh a bounded snapshot before
selection. Only resolved ratings are used; each average is returned as
measured quality evidence scoped to the model key and optional task. This
avoids running asynchronous store I/O inside synchronous selection.

```python
from feedback_manager import (
    CloseFeedbackRequest,
    FeedbackIdRequest,
    FeedbackManager,
)
from agmodelselect import ModelKey, ModelRuntime, RuntimeConfig
from agmodelselect.integrations.ecosystem import (
    FeedbackQualityConfig,
    FeedbackQualityEvaluator,
    FeedbackRefreshRequest,
    ModelQualityFeedbackRequest,
)

feedback_manager = FeedbackManager()
feedback = FeedbackQualityEvaluator(FeedbackQualityConfig(manager=feedback_manager))
event = await feedback.submit(ModelQualityFeedbackRequest(key=ModelKey(id="model-a"), score=0.82))
await feedback_manager.acknowledge(FeedbackIdRequest(feedback_id=event.feedback_id))
await feedback_manager.mark_handled(FeedbackIdRequest(feedback_id=event.feedback_id))
await feedback_manager.resolve(CloseFeedbackRequest(feedback_id=event.feedback_id))
await feedback.refresh(FeedbackRefreshRequest())
runtime = ModelRuntime(RuntimeConfig(evaluator=feedback))
```

### Resourcera resource admission

`execute_with_resources` acquires a Resourcera admission lease before it calls
`ModelRuntime.aexecute`. It returns both the normal execution result and the
admission decision. Start and close the `ResourceManager` in the application;
the helper does not take ownership of it. Admission rejection raises the
structured AGModelSelect `busy` error and does not run the model.

```python
from agmodelselect.integrations.ecosystem import (
    ResourceExecutionRequest,
    execute_with_resources,
)
from resourcera import ResourceManager, WorkloadRequirements

async with ResourceManager() as resources:
    outcome = await execute_with_resources(
        ResourceExecutionRequest(
            runtime=runtime,
            manager=resources,
            execution=execution_request,
            requirements=WorkloadRequirements(memory="1GiB"),
        )
    )
```

### Sufficiency Engine task readiness

`assess_task_readiness` runs the application-configured `SufficiencyEngine`
with one `AssessmentRequest`. Supply the engine's model callback and any
clarification policy when constructing it. The helper does not select or
execute a model; the application can require `result.sufficient` before
continuing.

```python
from agmodelselect.integrations.ecosystem import (
    TaskReadinessRequest,
    assess_task_readiness,
)
from sufficiency_engine import AssessmentRequest, EngineDependencies, SufficiencyEngine


async def model_call(messages):
    return {
        "requirements": [
            {
                "key": "use_case",
                "description": "The task the model must perform",
                "classification": "mandatory",
                "status": "unresolved",
                "necessity": "must_ask",
                "reason": "Model selection depends on the task.",
                "question": "What task should the model perform?",
                "answer_type": "string",
            }
        ]
    }


sufficiency_engine = SufficiencyEngine(EngineDependencies(model_call=model_call))
readiness = await assess_task_readiness(
    TaskReadinessRequest(
        engine=sufficiency_engine,
        assessment=AssessmentRequest(task="Choose a model", preview_only=True),
    )
)
if not readiness.sufficient:
    return readiness.questions
```

## Optional framework bridges

Each optional extra adds bridge functions under `agmodelselect.integrations`.
Pass the resulting `ExecutionBinding` to registration; framework types do
not appear in descriptors or execution requests.

| Extra | Function | Request | Supported interface |
| --- | --- | --- | --- |
| `langchain` | `langchain_chat` | `AdapterRequest` | `invoke` / `ainvoke` with a string prompt and string `content` |
| `langchain` | `langchain_embeddings` | `AdapterRequest` | `embed_documents` / `aembed_documents` |
| `agno` | `agno_agent` | `AdapterRequest` | Non-streaming `Agent.run` / `arun` with string `content`; install the agent's provider SDK separately |
| `openai` | `openai_responses` | `OpenAIResponsesRequest` | Configured Responses API clients; text from `output_text` |

Bridges fail with `invalid_contract` if the supported methods are absent and
with `invalid_output` if the result is not text or a valid embedding output.
The stock bridges do not translate tools, message histories, arbitrary
structured output, or framework streaming. For those, implement an
`ExecutionBinding` using the
[`agmodelselect-extend`](../agent-skills/agmodelselect-extend.md) skill.

## Run the examples offline

No provider API key is needed; the framework examples use local models or a
mock HTTP transport:

```bash
uv run --extra langchain python examples/optional_models.py langchain
uv run --extra agno --extra openai python examples/optional_models.py agno
```
