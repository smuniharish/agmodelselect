---
name: agmodelselect-extend
description: >-
  Use this skill when extending agmodelselect itself rather than using it:
  writing a reusable adapter that turns an in-house or unsupported LLM client
  into an ExecutionBinding (sync, async, streaming, health probe, usage,
  retryable errors); implementing a durable MetadataStore on SQL, Redis,
  DynamoDB, or similar with revision compare-and-swap and restart
  reattachment; writing a MetricEvaluator that feeds measured quality, cost,
  or latency evidence into selection; or writing an EventSink that forwards
  agmodelselect events to logging, metrics, or tracing. Includes an
  executable store contract. Do not use it to register models, choose a
  strategy, or debug a selection with existing components (use
  agmodelselect), or to build a provider SDK or tracing backend itself.
license: Apache-2.0
compatibility: >-
  Python 3.12–3.14 with agmodelselect 0.1.x installed. The store contract
  and templates run offline with pytest; scripts/check_store.py writes only
  to temporary directories.
metadata:
  version: "0.1.0.dev0"
  documentation: "https://agmodelselect.readthedocs.io"
---

# agmodelselect-extend

agmodelselect has four extension points. A store subclasses the
`MetadataStore` base class; the others are structural contracts that need
no subclassing.

| Extension | Contract | Template | Proof |
| --- | --- | --- | --- |
| Framework or client adapter | function returning `ExecutionBinding` | `assets/adapter_template.py` | `assets/test_adapter.py` |
| Durable metadata store | `MetadataStore` base class | `assets/store_template.py` | `scripts/check_store.py`, `assets/test_store_contract.py` |
| Metric evidence | `MetricEvaluator` callable | [references/evaluator.md](references/evaluator.md) | project tests |
| Event forwarding | `EventSink` callable | [references/evaluator.md](references/evaluator.md) | project tests |

## Workflow

Copy this checklist and keep it current:

```text
- [ ] 1. Extension point chosen and its reference read
- [ ] 2. Template copied and adapted to the real dependency
- [ ] 3. Template tests or the store contract pass unchanged
- [ ] 4. No credentials, payloads, or live objects in metadata or events
- [ ] 5. Wired through RuntimeConfig or registration, project tests pass
```

1. Read the reference for the chosen extension:
   [references/adapter.md](references/adapter.md),
   [references/store.md](references/store.md), or
   [references/evaluator.md](references/evaluator.md).
2. Copy the template into the project and replace only the dependency
   specific parts: the client calls, or the store. SQLite, PostgreSQL, and
   Redis stores are built in (`agmodelselect.stores`); write a store only
   for another database, starting from the closest built-in module.
3. Prove it.
   - Adapter: adapt `assets/test_adapter.py` to a fake of the real client
     and run it. It must cover sync, async, streaming, retryable versus
     permanent failures, and a health probe that never generates.
   - Store: from the project, run
     `python scripts/check_store.py package.module:create_store --path src`
     until it prints `All 9 store promises held.`, then add
     `assets/store_contract.py` and `assets/test_store_contract.py` to the
     project's tests. Never weaken a promise to make it pass.
4. Check what leaves the process. Descriptors and stores hold JSON
   metadata only, and credential-like metadata keys are rejected. Events
   carry only identifiers, counts, and error codes.
5. Wire it in: `ModelRuntime(RuntimeConfig(store=..., evaluator=...,
   event_sink=...))`, or pass an adapter's binding to
   `ModelRegistrationRequest(binding=...)`. Run the project's tests.

## Rules

- One request object in, typed contract out. Adapter factories take a
  single frozen request object, like `AdapterRequest`.
- Raise `RetryableModelError` only for failures that are safe to repeat.
  The runtime still retries only when the caller sets `idempotent=True`.
- Report `Usage` only from the provider's real numbers, with a `unit`.
- A store raises `revision_conflict()` from `agmodelselect.persistence`
  on a revision mismatch. It never merges, retries, or overwrites.
- A store never restores model objects. After a restart, callers reattach
  through `ModelUpdateRequest(model=...)`.
- An evaluator returns evidence with its true `source`. It never returns
  zero for an unknown value, and never calls the model.
- An event sink must be fast and must not raise. The runtime logs and
  suppresses sink failures, but slow sinks slow every operation.
