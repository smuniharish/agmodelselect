# AGModelSelect

AGModelSelect chooses which of your LLM deployments should handle a task. You register the
models you already have, from LangChain, Agno, CrewAI, a provider SDK, or your own code, each with
a typed profile. For every request it checks each deployment against the task's requirements and
your policies, ranks the ones that qualify, and returns your original model object with an
explanation. Your application keeps calling the model; AGModelSelect never connects to a
provider.

![AGModelSelect architecture](assets/diagrams/architecture-overview.png)

## What it checks and ranks

- **Hard constraints** decide eligibility: capabilities, modalities, context and output tokens,
  generation settings (reasoning effort, thinking budget, sampling), knowledge cutoff,
  concurrency, cost, latency, benchmark quality, availability, and governance rules such as
  allow and deny lists, approved versions, data classifications, location, and custom policies.
- **Ranking** orders only eligible deployments by quality, cost, latency, context, throughput,
  preferred capabilities, and, when supplied, the outcome history recorded by
  [Feedback Manager](https://pypi.org/project/feedback-manager/).
- **Evidence** is timestamped and sourced. Unknown, stale, or future-dated values never satisfy
  a hard limit, and every decision reports what was unknown.

## Documentation

**Getting started**

- [Installation](getting-started/installation.md): install the package and the optional AGXAI extra.
- [Quickstart](getting-started/quickstart.md): register two deployments and select one.

**User guide**

- [Registration](guide/registration.md): profiles, deployments, `SelectableLLM`, and lifecycle.
- [Discovery](guide/discovery.md): filter deployments and list the eligible ones.
- [Evaluation](guide/evaluation.md): context, generation settings, concurrency, and cost for one
  deployment.
- [Selection](guide/selection.md): governance constraints, ranking strategies, and explanations.
- [Evidence ingestion](guide/evidence.md): availability, benchmarks, performance, and freshness.
- [Outcome feedback](guide/feedback.md): report executions, rank by their history, and record
  decisions with AGXAI.
- [Extension](guide/extending.md): profile integrations, custom policies, and evidence sources.
- [Error handling](guide/errors.md): error codes and how to handle them.

**Reference**

- [Architecture](architecture/index.md): components, data flow, and boundaries.
- [Security](security.md): trust model, guarantees, and application responsibilities.
- [API reference](api/index.md): every public request and response contract.
- [Examples](examples/index.md) and [Agent Skills](agent-skills/index.md).
