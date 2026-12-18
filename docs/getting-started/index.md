# Getting started

AGModelSelect supports Python 3.12–3.14. AGXAI, feedback-manager,
Resourcera, and Sufficiency Engine are installed as required ecosystem
dependencies. Provider and framework SDKs remain optional.

<div class="grid cards" markdown>

-   :material-download:{ .lg .middle } __[Installation](installation.md)__

    ---

    Install AGModelSelect and, only if needed, the framework extras.

-   :material-play-circle-outline:{ .lg .middle } __[Quickstart](quickstart.md)__

    ---

    Register three models, select one under a cost limit, read the
    rejections, and execute the decision.

</div>

## The five steps

Every application follows the same steps. Each one is a single call that takes
one request object.

| Step | Call | What happens |
| --- | --- | --- |
| Register | `runtime.register(ModelRegistrationRequest(...))` | Store a descriptor and, optionally, attach a live model |
| Discover | `runtime.discover(ModelDiscoveryRequest(...))` | Find models by category, capability, provider, or tag |
| Evaluate | `runtime.evaluate(ModelEvaluationRequest(...))` | Check one model against requirements, with evidence |
| Select | `runtime.select(ModelSelectionRequest(...))` | Reject ineligible models, rank the rest, plan fallbacks |
| Execute | `runtime.execute(ModelExecutionRequest(...))` | Run the chosen model or plan; nothing ran before this |

Between selecting and executing, your application can log the decision, show
it to a reviewer, or require approval. AGModelSelect does not decide that for
you.
