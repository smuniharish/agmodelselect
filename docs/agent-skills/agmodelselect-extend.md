# The agmodelselect-extend skill

The `agmodelselect-extend` skill teaches a coding agent to extend
AGModelSelect rather than use it:

- an **adapter** turns an in-house or unsupported LLM client into an
  `ExecutionBinding`, with sync, async, streaming, a health probe, usage, and
  retryable errors;
- a **metadata store** keeps the registry in SQL, Redis, DynamoDB, or similar,
  with revision compare-and-swap and explicit reattachment after a restart;
- a **metric evaluator** feeds measured quality, cost, or latency into
  selection;
- an **event sink** forwards events to logging, metrics, or tracing.

[:material-github: View on GitHub](https://github.com/smuniharish/agmodelselect/tree/main/agmodelselect-skills/skills/agmodelselect-extend){ .md-button }
[:material-download: Install](index.md#agentic-installation){ .md-button }

## When the agent uses it

The agent loads the skill to write, test, or debug one of these extensions.
To register models, choose a model, or execute one, it hands over to the
[agmodelselect skill](agmodelselect.md).

## Workflows

=== "An adapter"

    1. Find the client's call methods in the version the project pins.
    2. Copy `assets/adapter_template.py` and map the client's request and
       response to the category's input and output.
    3. Adapt `assets/test_adapter.py` to a fake of the real client and run
       it. It covers sync, async, streaming, retryable versus permanent
       failures, and a health probe that never generates.

=== "A metadata store"

    1. Check `agmodelselect.stores` first: SQLite, PostgreSQL, and Redis
       stores are built in and already pass the contract.
    2. For another database, subclass `MetadataStore`, starting from the
       closest built-in module, and return it from the factory in
       `assets/store_template.py`.
    3. Run `scripts/check_store.py` against a fresh, disposable database.
       Fix the first broken promise and rerun until every promise holds.
    4. Pass the store with `RuntimeConfig(store=...)` and reattach models
       after a restart with `update`.

=== "An evaluator or event sink"

    1. Read `references/evaluator.md`.
    2. Return evidence with its true `source`. Never return zero for an
       unknown value, and never call the model from an evaluator.
    3. Keep an event sink fast, non-raising, and free of payloads.

## What's inside

```text
agmodelselect-extend/
├── SKILL.md                          # workflows, checklist, gotchas
├── references/
│   ├── adapter.md                    # binding shapes, errors, streaming, usage
│   ├── store.md                      # the nine store promises and reattachment
│   └── evaluator.md                  # metric evaluators and event sinks
├── scripts/
│   └── check_store.py                # runs the store promises without pytest
├── assets/
│   ├── adapter_template.py           # a gateway adapter to copy
│   ├── test_adapter.py               # the tests it must pass
│   ├── store_template.py             # the store factory the contract checks
│   ├── store_contract.py             # the nine promises, as code
│   └── test_store_contract.py        # the promises as pytest cases
└── evals/                            # test prompts, assertions, trigger queries
```

The templates run as they are: their tests pass against AGModelSelect alone,
so the agent starts from working code and changes one piece at a time.

## The store contract check

`scripts/check_store.py` loads a store factory, a callable that takes a
directory and returns a store, and checks every promise without pytest:

```bash
python scripts/check_store.py store_template:create_store --path assets
```

```text
PASS  missing_record_reads_none
PASS  create_then_read_round_trips
PASS  create_over_existing_conflicts
PASS  stale_revision_conflicts_and_changes_nothing
PASS  matching_revision_replaces_and_deletes
PASS  versions_are_distinct_keys
PASS  reads_are_detached_copies
PASS  concurrent_creates_have_one_winner
PASS  restart_keeps_metadata_but_not_runtime_objects
All 9 store promises held.
```

| Option | Effect |
| --- | --- |
| `--path DIR` | Import the factory's module from this directory instead of the current one |
| `--json` | Print one JSON object for the agent to parse |

It exits with `0` when every promise holds, `1` when one is broken, and `2`
when the factory can't be loaded.

## Learn more

- [Extending](../guide/extending.md): the extension points.
- [Persistence and reattachment](../guide/persistence.md): what a store
  keeps, and what it must not.
