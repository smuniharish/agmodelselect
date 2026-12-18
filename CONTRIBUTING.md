# Contributing

Thank you for improving AGModelSelect. Contributions should keep its focus: a
model registry and selection layer for LLM applications, not an agent
framework, a provider SDK, or a model gateway.

Keep model execution framework-neutral. AGXAI, feedback-manager, Resourcera,
and Sufficiency Engine are required ecosystem dependencies; framework and
provider SDKs remain optional extras, with their bridges in
`agmodelselect.integrations`. Model objects are plain Python objects that
implement a category contract or are wrapped in an `ExecutionBinding`.

## Before opening a change

1. Read the
   [architecture overview](https://agmodelselect.readthedocs.io/en/latest/architecture/).
2. Open an issue first for changes to the public contracts, selection or
   fallback behavior, the storage protocol, or an integration.
3. Keep each change focused, with tests and documentation for anything a user
   can observe.

## Development setup

Python 3.12–3.14 and [uv](https://docs.astral.sh/uv/) are required.

```bash
uv sync --locked --all-extras
uv run ruff check .
uv run ruff format --check .
uv run pyrefly check
uv run pytest --cov
```

The default test run needs no services, network, or API keys:
integration tests use local fixtures or a mock HTTP transport, and skip when
their extra is absent. `pyproject.toml` enforces 100% line and branch coverage
with every extra installed; close gaps with behavior tests, not pragmas.
See [Testing](https://agmodelselect.readthedocs.io/en/latest/development/testing/).

After changing a dependency range, regenerate the lock file with
`uv lock --upgrade`. Never commit credentials, local environments, or
generated reports.

## Documentation and diagrams

Public documentation explains purpose, component responsibilities, supported
integrations, public interfaces, extension points, and user-facing behavior.
Keep examples, compatibility limits, error handling, and security guarantees
explicit, and check every claim against the code. Report suspected secrets or
vulnerabilities privately as described in
[SECURITY.md](https://github.com/smuniharish/agmodelselect/blob/main/SECURITY.md).

### Building documentation

```bash
uv sync --locked --group docs --extra langchain --extra agno --extra openai
uv run zensical build --strict
uv run python scripts/check_site_links.py
```

The second command checks every local link, anchor, image, script, and
stylesheet of the built site, plus the relative links of the repository's own
Markdown files.

Diagrams are Mermaid sources under
[`diagrams/`](https://github.com/smuniharish/agmodelselect/tree/main/diagrams),
rendered to PNG with Mermaid CLI 12.2.0, which needs Node.js 22.13 or later.
Documentation uses only the rendered PNGs. Render with an installed
Chromium-based browser such as Microsoft Edge, so Puppeteer doesn't download
its own:

```bash
npm install --global @mermaid-js/mermaid-cli@12.2.0
PUPPETEER_EXECUTABLE_PATH="/path/to/msedge" node scripts/render-diagrams.mjs
node scripts/render-diagrams.mjs --check
```

Commit a changed diagram source together with its rendered image and the
updated `docs/assets/diagrams/manifest.json`.

## Agent Skills

The skills under
[`agmodelselect-skills/`](https://github.com/smuniharish/agmodelselect/tree/main/agmodelselect-skills)
document the public API for coding agents. When a public contract changes,
update `references/API.md` and the affected guidance; `tests/skill` fails
until the reference matches the code. Keep each skill's `metadata.version`
equal to the package version.

## Pull requests

- Describe the user-visible impact, including any effect on selection,
  execution, fallback, or what is stored or emitted in events.
- Add or update tests for every behavior change.
- Update the affected documentation pages and the
  [changelog](https://github.com/smuniharish/agmodelselect/blob/main/CHANGELOG.md).
- Make sure formatting, lint, type checks, tests, the strict docs build, and
  the diagram check pass.

## Releases

Releases follow [semantic versioning](https://semver.org/). Validation runs in
GitHub Actions; publishing is a separate, manual maintainer action. GitHub
Actions never uploads distributions to PyPI and never creates a GitHub
release.

1. Merge a pull request that sets the version and updates the changelog.
2. Push the tag `vX.Y.Z`. The release preflight runs the full CI, checks that
   the tag matches the package version, builds the distributions, runs
   `twine check`, and smoke-tests the wheel, the source distribution, and the
   extras.
3. Download the `distributions` artifact and verify `SHA256SUMS`.
4. A maintainer publishes to PyPI and creates the GitHub release.

## Code of conduct

Everyone taking part in this project is expected to follow the
[code of conduct](https://github.com/smuniharish/agmodelselect/blob/main/CODE_OF_CONDUCT.md).
