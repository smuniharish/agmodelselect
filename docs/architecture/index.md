# Architecture

![AGModelSelect architecture: the application talks to ModelRuntime, which owns the registry, discovery, evaluation, selection, and a separate execution path](../assets/diagrams/architecture-overview.png){ .diagram }

| Component | Module | Responsibility |
| --- | --- | --- |
| Runtime | `runtime` | The public operations; one request object per call |
| Contracts | `contracts`, `operations` | Frozen, validated Pydantic requests and results |
| Categories | `categories` | Typed inputs, outputs, and `Protocol`s per model category |
| Registry | `registry` | Revisioned records, lifecycle transitions, and process-local bindings |
| Discovery | `discovery` | Filter matching shared by listing, discovery, and evaluation |
| Evaluation | `evaluation` | Hard constraints, evidence precedence, and rejections |
| Selection | `selection` | Ranking, tie-breaking, and revision-bound plans |
| Execution | `execution` | Timeouts, bounded retries, fallback, and output validation |
| Persistence | `persistence` | The `MetadataStore` base class and the in-memory store |
| Durable stores | `stores` | SQLite, PostgreSQL (extra), and Redis (extra) metadata stores |
| Observability | `observability` | Structured events and the `EventSink` protocol |
| Integrations | `integrations`, `integrations.ecosystem` | Optional framework bridges plus explicit AGXAI, feedback-manager, Resourcera, and Sufficiency Engine adapters |

## Design decisions

**Selection never executes.** Selection reads metadata and evidence only, so
a decision can be logged, reviewed, or approved before anything runs. The
alternative, routing inside the call, hides the decision and makes approval
impossible.

**Hard constraints before soft preferences.** Ineligible models are removed
before scores are normalized, so a strong score can't buy past a limit, and
rejected models don't distort the scale of the eligible ones.

**Unknown is not zero.** A missing cost is not free and a missing latency is
not instant. Hard limits reject unknown values; ranking handles them by an
explicit policy.

**Metadata and runtime objects are separate.** Descriptors are serializable
and stored. Model objects stay in the process that attached them and are
reattached explicitly after a restart. Nothing is pickled or imported from
metadata.

**Category contracts, not one signature.** An embedding model or reranker
doesn't pretend to be a text generator. Each category has typed input and
output, so outputs are validated.

**Plans bind revisions.** An execution plan names each model's revision. If
a model changes after selection, executing the old plan fails or falls back
instead of silently running different code.

The required ecosystem packages stay at explicit boundaries: AGXAI records
selection evidence, feedback-manager supplies refreshed quality ratings,
Resourcera admits resource-bounded executions, and Sufficiency Engine checks
whether the task is ready to proceed. None of these calls execute as a hidden
side effect of `select()`.

## Decision flow

![Sequence: the application registers, discovers, evaluates, and selects; inspects the decision; then sends an explicit execution request that calls the model](../assets/diagrams/decision-flow.png){ .diagram }

## Concurrency

Registry writes are atomic and revision-checked in the store, so concurrent
registration of one key has exactly one winner and a stale update fails with
`conflict`. Reads return detached copies. Synchronous model callables run on
a bounded worker pool, so a slow model can't create unbounded threads.

## Diagrams

The diagrams are rendered from Mermaid sources in
[`diagrams/`](https://github.com/smuniharish/agmodelselect/tree/main/diagrams)
to PNG with `node scripts/render-diagrams.mjs`, and CI checks that the PNGs
are current.
