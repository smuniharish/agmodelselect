# Testing

```bash
uv sync --locked
uv run pytest --cov --cov-report=term-missing
uv run pyrefly check
uv run ruff check .
uv run ruff format --check .
uv build
```

Tests need no framework SDK, credentials, or database. The suite checks the selection boundary by
blocking integration imports and network access, and by registering an opaque object that raises if
inspected. Coverage requires 100% of reachable lines and branches.

CI checks Python 3.12, 3.13, and 3.14, the lowest direct dependencies on Python 3.12, and installs the
wheel and source distribution in separate environments.

Run the opt-in in-memory benchmark with `uv run pytest -m benchmark -s`.

```bash
uv sync --locked --group docs
uv run zensical build --strict
uv run python scripts/check_site_links.py
node scripts/render-diagrams.mjs --check
```
