# User guide

AGModelSelect separates five concerns, and each has its own page:

<div class="grid cards" markdown>

-   :material-database-plus-outline:{ .lg .middle } __[Registration](registration.md)__

    ---

    Descriptors, keys, capabilities, evidence, and attaching live models.

-   :material-magnify:{ .lg .middle } __[Discovery](discovery.md)__

    ---

    Filter the registry by category, capability, provider, modality, or tag.

-   :material-clipboard-check-outline:{ .lg .middle } __[Evaluation](evaluation.md)__

    ---

    Hard constraints, evidence precedence, and structured rejections.

-   :material-podium:{ .lg .middle } __[Selection](selection.md)__

    ---

    Strategies, missing-metric policies, tie-breaking, and fallback plans.

-   :material-play-outline:{ .lg .middle } __[Execution](execution.md)__

    ---

    Category contracts, sync, async, streaming, timeouts, retries, and
    fallback execution.

-   :material-heart-pulse:{ .lg .middle } __[Lifecycle and health](lifecycle.md)__

    ---

    Lifecycle states, valid transitions, and optional health probes.

-   :material-content-save-outline:{ .lg .middle } __[Persistence](persistence.md)__

    ---

    Metadata stores and reattaching live models after a restart.

-   :material-alert-circle-outline:{ .lg .middle } __[Errors and events](errors.md)__

    ---

    Error codes, validation, and the observability event stream.

-   :material-puzzle-outline:{ .lg .middle } __[Extending](extending.md)__

    ---

    Custom models, capabilities, evaluators, stores, and event sinks.

</div>

AGModelSelect targets LLM workloads: language and reasoning models, embedding
models, and rerankers. Each category has its own execution contract, so an
embedding model or reranker never has to look like a text generator.
