# Validating the agmodelselect skills

The `agmodelselect` and `agmodelselect-extend` skills are validated in three
ways: automated checks on every change, evaluations against real tasks, and
a review of every claim against its source.

## Automated checks

Run from the repository root:

```bash
uv run pytest tests/skill
uvx --from skills-ref agentskills validate agmodelselect-skills/skills/agmodelselect
uvx --from skills-ref agentskills validate agmodelselect-skills/skills/agmodelselect-extend
```

`tests/skill` runs offline in continuous integration. For both skills it
checks that:

- the frontmatter passes `skills-ref`. `name` matches the directory, the
  description starts with "Use this skill when" and says when not to use
  it, `license` is `Apache-2.0`, and `metadata.version` equals the
  installed package version;
- `SKILL.md` has fewer than 500 lines and links every reference;
  `references/` is one level deep, and every relative link resolves;
- `SKILL.md` mentions every bundled script and asset;
- `evals/evals.json` and `evals/trigger_queries.json` are well formed. The
  trigger queries are balanced, split into training and validation sets,
  and no query triggers both skills;
- the skills CLI discovers both skills through `skills.sh.json`.

It checks that `references/API.md` matches the code exactly:

- every public `ModelRuntime` operation, with its request and result type;
- the required and optional fields of every documented request, result,
  and shared contract;
- the values of every documented enumeration, in order.

It also runs the bundled code:

- `agmodelselect/scripts/verify_setup.py` passes with warnings treated as
  errors, prints valid JSON with `--json`, and requires the package's
  declared dependency ranges;
- `agmodelselect/assets/test_selection_policy.py` passes;
- the `agmodelselect-extend` adapter and store templates pass their tests;
- `agmodelselect-extend/scripts/check_store.py` handles three cases:
    - it passes the template's built-in SQLite store;
    - it names the restart promise that a volatile in-memory store breaks;
    - it exits with code 2 for a factory it can't load.

CI also runs both scripts against the built wheel.

## Evaluations

Each skill has an `evals/` folder, in the format described in
[Evaluating skills](https://agentskills.io/skill-creation/evaluating-skills):

- `evals.json`: realistic tasks with input files, an expected result, and
  assertions a grader can verify.
- `trigger_queries.json`: 20 requests that should or shouldn't load the
  skill, with near misses that belong to the other skill, split into
  training and validation sets.

To evaluate a change:

1. Copy each task's input files into fresh workspaces, one with the skill
   and one without.
2. Run each task in a new agent session. The session without the skill can
   read the installed package but not the skill, the docs, or the
   repository's source.
3. Grade every assertion as passed or failed, with the evidence. Record
   time and tool calls.
4. Compare the two variants. Change the skill where the agent went wrong
   with it, or where it did no better than without it, then run the
   evaluation again.

Keep workspaces and benchmark files out of the repository. No evaluation
results have been recorded for agmodelselect yet; add them here, with the
package version, when a run is complete.

## Source review

Automated checks can't tell whether guidance is correct. For every change,
check each snippet and claim against its source:

| Claim area | Source of truth |
| --- | --- |
| Public imports and the package version | [`src/agmodelselect/__init__.py`](../../src/agmodelselect/__init__.py) and [`pyproject.toml`](../../pyproject.toml) |
| Runtime operations and configuration | [`src/agmodelselect/runtime.py`](../../src/agmodelselect/runtime.py) |
| Registry, lifecycle, and revisions | [`src/agmodelselect/registry.py`](../../src/agmodelselect/registry.py) |
| Evidence, eligibility, and rejections | [`src/agmodelselect/evaluation.py`](../../src/agmodelselect/evaluation.py) |
| Strategies, ranking, and fallback plans | [`src/agmodelselect/selection.py`](../../src/agmodelselect/selection.py) |
| Execution, retries, timeouts, and streaming | [`src/agmodelselect/execution.py`](../../src/agmodelselect/execution.py) and [`src/agmodelselect/_binding.py`](../../src/agmodelselect/_binding.py) |
| Storage boundary | [`src/agmodelselect/persistence.py`](../../src/agmodelselect/persistence.py) |
| Events | [`src/agmodelselect/observability.py`](../../src/agmodelselect/observability.py) |
| Framework adapters | [`src/agmodelselect/integrations/`](../../src/agmodelselect/integrations/) |
| Working patterns | [`examples/`](../../examples/) and [`tests/`](../../tests/) |

If a behavior has no implementation, test, or documentation, leave it out
of the skill rather than infer it.

## Routing matrix

Check that the descriptions send each task to the right skill:

| Task | Skill | Route | Avoids |
| --- | --- | --- | --- |
| "Replace our if/else model routing." | `agmodelselect` | Register models with honest evidence, select by policy, execute the plan. | Executing during selection, or inventing metrics. |
| "Why was nothing selected?" | `agmodelselect` | Read `decision.rejected` reasons. | Loosening hard constraints silently. |
| "Fall back to a backup model." | `agmodelselect` | A fallback plan, with `idempotent=True` and `allow_fallback=True`. | Retrying non-idempotent requests. |
| "Use our LangChain chat model." | `agmodelselect` | The built-in `langchain_chat` adapter. | Writing a new adapter. |
| "Support our in-house gateway client." | `agmodelselect-extend` | The adapter template and its tests. | Leaking framework types into descriptors. |
| "Persist the registry in PostgreSQL." | `agmodelselect` | The built-in `PostgresMetadataStore`, then reattach models after a restart. | Writing a new store, or pickling model objects. |
| "Persist the registry in MySQL." | `agmodelselect-extend` | A `MetadataStore` subclass, `check_store.py`, and the contract tests. | Pickling model objects, or weakening a promise. |
| "Feed measured latency into selection." | `agmodelselect-extend` | A `MetricEvaluator` over a preloaded snapshot. | Calling models or the network during selection. |
| "Benchmark or fine-tune a model." | Neither | Not this package's purpose. | Inventing capabilities. |
