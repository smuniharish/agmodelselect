# Testing

```bash
uv run pytest --cov
```

Warnings are errors, and coverage must stay at 100% of lines and branches.
Close a gap with a test that proves the behavior, or remove code that cannot be
reached; do not exclude it with a pragma. Core tests never install or call
provider SDKs or paid APIs.

| Suite | Covers |
| --- | --- |
| `tests/contract` | Request validation, serialization, immutability, and custom capabilities |
| `tests/unit` | Registry, selection (including property-based tests), execution, and the runnable examples |
| `tests/concurrency` | Concurrent registration of one key: a single winner and no torn reads |
| `tests/integration` | The optional bridges, with local fakes or mocked HTTP, and the built-in metadata stores against the store contract; skipped when an extra or server is absent |
| `tests/skill` | The Agent Skills: structure, API reference accuracy, scripts, and templates |
| `tests/performance` | The opt-in benchmark (`-m benchmark`) |

To run the integration tests with every extra:

```bash
uv sync --python 3.12 --locked --all-extras
uv run --no-sync pytest tests/integration
```

## Database stores

The PostgreSQL and Redis store tests need disposable servers. Without them,
those tests skip and the coverage floor fails. Start both with Podman (or
Docker) and point the tests at them; each test uses its own table or key
namespace and removes it afterwards:

```bash
podman run -d --rm --name agms-test-postgres -p 55432:5432 \
  -e POSTGRES_USER=agms -e POSTGRES_PASSWORD=agms-local-test -e POSTGRES_DB=agms \
  postgres:18-alpine
podman run -d --rm --name agms-test-redis -p 56379:6379 redis:8

export AGMODELSELECT_TEST_POSTGRES_URL=postgresql://agms:agms-local-test@127.0.0.1:55432/agms
export AGMODELSELECT_TEST_REDIS_URL=redis://127.0.0.1:56379/0
uv run pytest --cov

podman stop agms-test-postgres agms-test-redis
```

CI runs the same images as job services.

## Static checks

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyrefly check
```

## Documentation

```bash
uv sync --group docs --extra langchain --extra agno --extra openai
uv run zensical build --strict
uv run python scripts/check_site_links.py
```

The diagrams are rendered from `diagrams/*.mmd` with Mermaid CLI. Point
Puppeteer at an installed Chromium-based browser, such as Microsoft Edge,
instead of downloading one:

```bash
npm install --global @mermaid-js/mermaid-cli@12.2.0
PUPPETEER_EXECUTABLE_PATH="/path/to/msedge" node scripts/render-diagrams.mjs
node scripts/render-diagrams.mjs --check
```

On Windows, Edge is at
`C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe`. The `--check`
mode only compares source checksums with `docs/assets/diagrams/manifest.json`,
so it needs neither Mermaid CLI nor a browser.
