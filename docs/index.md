---
hide:
  - navigation
  - toc
---

<div class="ams-hero" markdown>

# AGModelSelect

<p class="ams-tagline">A framework-independent registry and selection
engine for LLM-stack models. Register language, reasoning, embedding, and
reranking models; choose one under hard constraints with honest evidence;
read why; then execute it with one explicit call.</p>

[Get started](getting-started/index.md){ .md-button .md-button--primary }
[Browse examples](examples/index.md){ .md-button }
[API reference](api/index.md){ .md-button }

</div>

## Why AGModelSelect

Model routing usually starts as an `if` statement and becomes a tangle of
provider SDK calls, hard-coded prices, and fallbacks nobody can explain.
AGModelSelect keeps the models in a typed registry, separates rules that must
hold from preferences that rank, and returns every decision with the evidence
behind it. Nothing runs until your application says so.

<div class="grid cards" markdown>

-   :material-shield-check-outline:{ .lg .middle } __Hard limits are hard__

    ---

    A model that breaks a hard limit, or whose value is unknown, is rejected
    with a structured reason. It is never ranked, never silently chosen, and
    never used as a fallback.

-   :material-file-document-check-outline:{ .lg .middle } __Honest evidence__

    ---

    Every metric is labelled declared, estimated, or measured. Unknown stays
    unknown; AGModelSelect never invents a cost, latency, or quality value.

-   :material-scale-balance:{ .lg .middle } __Explainable, deterministic ranking__

    ---

    Six strategies, configurable missing-data handling, and a total tie-break
    order. The same registry and request always produce the same decision.

-   :material-hand-back-right-outline:{ .lg .middle } __Selection never executes__

    ---

    Select, inspect, approve, then execute a revision-bound plan. A model
    that changed after the decision is not silently run.

-   :material-puzzle-outline:{ .lg .middle } __Framework-independent__

    ---

    Models remain plain Python objects; no framework or provider SDK is
    required. Ecosystem integrations add provenance, feedback, resource
    admission, and readiness assessment.

-   :material-sync:{ .lg .middle } __Sync, async, and streaming__

    ---

    Category-specific contracts for generation, embedding, and reranking,
    with timeouts, bounded retries, and fallback only when explicitly
    authorized.

</div>

## Thirty-second tour

![AGModelSelect architecture: the application talks to ModelRuntime, which owns the registry, discovery, evaluation, selection, and a separate execution path](assets/diagrams/architecture-overview.png){ .diagram }

<!-- fmt: off -->
```python
--8<-- "examples/quickstart.py:main"
```
<!-- fmt: on -->

```text title="Output"
selected: small
rejected: large (metric_limit)
rejected: mystery (unknown_metric)
output: [small] Hello
```

`large` is better, but breaks the cost limit. `mystery` claims higher quality
but has no cost evidence, so the hard limit can't be proven. Both are
rejected with reasons. The [quickstart](getting-started/quickstart.md) walks
through the complete file.

## Where next

<div class="grid cards" markdown>

-   :material-rocket-launch-outline:{ .lg .middle } __[Getting started](getting-started/index.md)__

    ---

    Install the package and run your first selection.

-   :material-book-open-variant:{ .lg .middle } __[User guide](guide/index.md)__

    ---

    Registration, discovery, evaluation, selection, execution, lifecycle,
    and persistence in depth.

-   :material-robot-outline:{ .lg .middle } __[Agent Skills](agent-skills/index.md)__

    ---

    Teach Claude Code, Codex, Cursor, or GitHub Copilot to use and extend
    AGModelSelect correctly.

-   :material-sitemap-outline:{ .lg .middle } __[Architecture](architecture/index.md)__

    ---

    How the pieces fit, and why selection and execution are separate.

</div>
