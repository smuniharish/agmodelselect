# AGModelSelect

AGModelSelect helps applications choose among LLM deployments they already own. It checks hard
requirements first, ranks eligible candidates against supplied evidence, and returns the original
model reference. The application remains responsible for model calls and telemetry.

![AGModelSelect architecture](assets/diagrams/architecture-overview.png)

- [Quickstart](getting-started/quickstart.md): register and select a deployment.
- [Registration](guide/registration.md): reuse an existing object or implement `SelectableLLM`.
- [Evaluation](guide/evaluation.md): estimate cost and test token capacity.
- [Selection](guide/selection.md): rank candidates and enforce governance.
- [Evidence ingestion](guide/evidence.md): submit availability, benchmarks, and observations.
- [Outcome feedback](guide/feedback.md): rank by how earlier executions actually went.
- [API reference](api/index.md): see the typed request and response contracts.
