# Evaluating the skills

The skills are validated in three ways: automated checks on every change,
evaluations against real tasks, and a review of every claim against its
source.

## Automated checks

`tests/skill` runs offline in CI. For both skills it checks that:

- the frontmatter passes `skills-ref`, the name matches the directory, the
  description says when to use the skill and when not to, and
  `metadata.version` equals the package version;
- `SKILL.md` stays short, links every reference, and mentions every script
  and asset; every relative link resolves;
- the evals and trigger queries are well formed, balanced, and split into
  training and validation sets, and no query triggers both skills;
- `references/API.md` matches the code exactly: every operation, every
  contract's required and optional fields, and every enumeration's values;
- the setup check passes and emits valid JSON, the templates' tests pass, and
  `check_store.py` passes the SQLite template, names the promise a volatile
  store breaks, and exits with `2` for a factory it can't load.

CI also runs both scripts against the built wheel. Run the checks locally
with:

```bash
uv run pytest tests/skill
uvx --from skills-ref agentskills validate agmodelselect-skills/skills/agmodelselect
uvx --from skills-ref agentskills validate agmodelselect-skills/skills/agmodelselect-extend
```

## Evaluations

Each skill has an `evals/` folder in the
[Agent Skills evaluation format](https://agentskills.io/skill-creation/evaluating-skills):
realistic tasks with input files and gradable assertions, and 20 trigger
queries with near misses that belong to the other skill.

To evaluate a change, run each task in fresh agent sessions with and without
the skill, grade every assertion with evidence, and compare. No evaluation
results have been recorded yet; they will be published here with the package
version when a run is complete.

## Source review

Automated checks can't tell whether guidance is correct. Every snippet and
claim is checked against the source module, tests, or examples it describes.
If a behavior has no implementation, test, or documentation, it is left out
of the skill. The
[validation guide](https://github.com/smuniharish/agmodelselect/blob/main/agmodelselect-skills/validation/README.md)
lists the source of truth for each claim area and the routing matrix.
