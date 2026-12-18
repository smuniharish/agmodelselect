# The agmodelselect skill

The `agmodelselect` skill teaches a coding agent to add AGModelSelect to a
Python LLM application, and to work with it once it is there.

[:material-github: View on GitHub](https://github.com/smuniharish/agmodelselect/tree/main/agmodelselect-skills/skills/agmodelselect){ .md-button }
[:material-download: Install](index.md#agentic-installation){ .md-button }

## When the agent uses it

The agent loads the skill to:

- register language, reasoning, embedding, or reranking models;
- discover models by capability;
- choose a model under hard limits on cost, latency, quality, or memory;
- rank with a strategy, explain a decision, and plan fallbacks;
- execute the selected model sync, async, or streaming;
- use the LangChain, Agno, or OpenAI bridges and the required ecosystem adapters;
- debug a selection that returns nothing or an unexpected model, or a failed
  execution.

To write a new adapter, store, evaluator, or event sink, it hands over to the
[agmodelselect-extend skill](agmodelselect-extend.md).

## Workflow

1. Run `scripts/verify_setup.py` and fix every `FAIL` line.
2. Create one `ModelRuntime` per application boundary.
3. Register every model with a descriptor and honest, labelled evidence.
4. Put mandatory limits in `HardConstraints` and ranking intent in
   `SelectionPolicy`.
5. Inspect the decision, then execute it explicitly; fall back only when
   authorized.
6. Adapt `assets/test_selection_policy.py`, run the project's tests, and run
   the setup check again.

## What's inside

```text
agmodelselect/
├── SKILL.md                          # workflow, rules, gotchas
├── references/
│   ├── API.md                        # every operation, contract, and enumeration
│   ├── selection.md                  # constraints, evidence, strategies, plans
│   ├── execution.md                  # contracts, retries, timeouts, streaming
│   ├── integrations.md               # the four bridges and their boundaries
│   ├── lifecycle.md                  # states, transitions, health, restarts
│   └── TROUBLESHOOTING.md            # symptoms, causes, and fixes
├── scripts/
│   └── verify_setup.py               # offline environment and behavior check
├── assets/
│   └── test_selection_policy.py      # selection-policy tests to adapt
└── evals/                            # test prompts, assertions, trigger queries
```

`references/API.md` is checked against the code in CI, so its tables always
match the installed release.

## The setup check

`scripts/verify_setup.py` runs offline in the project's Python environment.
It checks Python, the package, and the required dependency ranges, then runs
a real select-then-execute cycle with local models:

```text
PASS  Python 3.12.16 (3.12 to 3.14 required)
PASS  agmodelselect 0.1.0.dev0 (0.1.x expected)
PASS  agxai 2.0.2 (>=2.0.2,<3 required)
PASS  feedback-manager 0.4.0 (>=0.4.0,<0.5 required)
PASS  pydantic 2.14.4 (>=2.14.4,<3 required)
PASS  resourcera 0.5.1 (>=0.5.1,<0.6 required)
PASS  sufficiency-engine 2.0.1 (>=2.0.1,<3 required)
INFO  optional integrations: langchain-core 1.9.5, agno 3.3.4, openai 2.54.0
PASS  selection picks the best eligible model (primary)
PASS  hard limits reject violating and unknown metrics with structured reasons
PASS  selection does not execute any model
PASS  selection is deterministic for the same registry and request
PASS  selection returns an execution plan with an alternative
PASS  without explicit authorization only the primary is attempted
PASS  authorized idempotent fallback executes the planned alternative
PASS  credential fields are rejected in descriptor metadata
All checks passed.
```

Versions vary by environment. Add `--json` to print one JSON object. It exits
with `0` when every check passes and `1` otherwise.
