<!--
Thanks for contributing to AGModelSelect! Please fill out this template;
it helps reviewers understand and validate your change quickly.
-->

## Summary

<!-- What does this PR change, and why? -->

## Related issue(s)

<!-- Link any related issues, e.g. "Closes #123". -->

## Type of change

- [ ] Bug fix
- [ ] New feature (contract, strategy, category, integration)
- [ ] Documentation
- [ ] Refactor / internal cleanup (no behavior change)
- [ ] Other (describe above)

## Checklist

- [ ] I read [CONTRIBUTING.md](../CONTRIBUTING.md).
- [ ] New/changed public behavior is covered by tests.
- [ ] `uv run ruff check .` and `uv run ruff format --check .` pass.
- [ ] `uv run pyrefly check` passes.
- [ ] `uv run pytest --cov` keeps 100% line and branch coverage.
- [ ] `uv run zensical build --strict` and `uv run python scripts/check_site_links.py` pass, and diagrams were re-rendered if
      a `diagrams/*.mmd` source changed.
- [ ] Relevant docs under `docs/` and the Agent Skills references were updated (if this changes public API or behavior).
- [ ] `CHANGELOG.md` has an entry (if this is a user-visible change).

## Selection and execution impact

<!--
Does this change which models are eligible, how they are ranked, when a model
is executed or retried, how fallback works, or what is stored or emitted in
events? Describe the effect, or write "None".
-->
