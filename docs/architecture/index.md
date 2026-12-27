# Architecture

![Application ownership and registry boundary](../assets/diagrams/architecture-overview.png)

The application owns the model and the call site. Registration composes an opaque Python reference
with a serializable `LLMProfile`, or reads the two properties of `SelectableLLM`. The concurrency-safe
registry publishes consistent snapshots of profile, reference, and evidence history. Selection reads
one snapshot and does not hold a lock while running a custom rule.

Evidence history is bounded per deployment (`RegistrySettings.max_evidence_records`) and ordered
by observation time. Each operation reads the clock once, so every candidate's evidence freshness
is judged at the same `evaluated_at`.

The evaluator checks hard constraints, including freshness, requested concurrency, and the
configured generation settings, and resolves comparable evidence. The ranker only sees eligible
deployments and normalizes the known ranking inputs. This keeps a cheap or capable model
from scoring its way past a hard limit. Model references appear only in the registry and in
non-serialized response fields. The decision explains the evaluated state, not the current health
of a deployment after the snapshot. Applications own any recheck and invocation.

Outcome feedback flows through Feedback Manager rather than the registry. The application reports
how executions went; `load_history` turns those records into an immutable snapshot that selection
uses as one more ranking input among eligible deployments. The Feedback Manager supplied to the
runtime may be scoped to a tenant, which then bounds every record written and read. Selection
itself performs no I/O, so a request and snapshot always produce the same decision. The
`agmodelselect.observability` module records finished decisions with AGXAI, and the
`agmodelselect.learning` module lets an application subscribe Feedback Manager's LearnWeave bridge
to turn outcomes into task-scoped experiences. Both are imported only when used and only observe,
so selection never loads AGXAI or LearnWeave and learned knowledge never feeds back into
eligibility or ranking. LearnWeave owns evidence assessment and knowledge governance, and reaches
RetrievalLoom itself; AGModelSelect keeps no learning engine, knowledge store, or vector index.

The registry is in-memory by design. External persistence, paid API access, streaming orchestration,
and training are not runtime responsibilities.
