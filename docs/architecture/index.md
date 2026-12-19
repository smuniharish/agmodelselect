# Architecture

![Application ownership and registry boundary](../assets/diagrams/architecture-overview.png)

The application owns the model and the call site. Registration composes an opaque Python reference
with a serializable `LLMProfile`, or reads the two properties of `SelectableLLM`. The concurrency-safe
registry publishes consistent snapshots of profile, reference, and evidence history. Selection reads
one snapshot and does not hold a lock while running a custom rule.

The evaluator checks hard constraints and resolves comparable evidence. The ranker only sees
eligible deployments and normalizes the known ranking inputs. This keeps a cheap or capable model
from scoring its way past a hard limit. Model references appear only in the registry and in
non-serialized response fields. The decision explains the evaluated state, not the current health
of a deployment after the snapshot. Applications own any recheck and invocation.

The registry is in-memory by design. External persistence, paid API access, streaming orchestration,
and training are not runtime responsibilities.
