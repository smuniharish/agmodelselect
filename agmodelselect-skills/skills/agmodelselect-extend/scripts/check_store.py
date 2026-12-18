"""Check a MetadataStore implementation against agmodelselect's store contract.

    python scripts/check_store.py my_store:create_store --path src
    python scripts/check_store.py my_store:create_store --json

FACTORY is ``module:callable``. The callable takes a directory and returns a
store kept there; calling it twice with one directory must open the same
data. Runs locally and writes only to temporary directories.

Exit codes: 0 every promise held, 1 a promise failed, 2 the factory could
not be loaded.
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

ASSETS = Path(__file__).resolve().parent.parent / "assets"


def load(target: str, path: str | None) -> Callable[..., Any]:
    module_name, separator, attribute = target.partition(":")
    if not separator or not module_name or not attribute:
        raise ValueError("FACTORY must look like module:callable")
    if path is not None:
        sys.path.insert(0, str(Path(path).resolve()))
    factory = getattr(importlib.import_module(module_name), attribute)
    if not callable(factory):
        raise TypeError(f"{target} is not callable")
    return factory


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("factory", help="module:callable returning a MetadataStore")
    parser.add_argument("--path", help="directory to put on sys.path before importing")
    parser.add_argument("--json", action="store_true", help="print one JSON object")
    arguments = parser.parse_args()

    sys.path.insert(0, str(ASSETS))
    from store_contract import run_contract

    try:
        factory = load(arguments.factory, arguments.path)
    except Exception as exc:
        message = f"could not load {arguments.factory}: {type(exc).__name__}: {exc}"
        if arguments.json:
            print(json.dumps({"ok": False, "error": message, "promises": []}))
        else:
            print(f"ERROR  {message}")
        return 2

    results = run_contract(factory)
    failed = [row for row in results if row.error]
    summary = (
        f"All {len(results)} store promises held."
        if not failed
        else f"{len(failed)} of {len(results)} store promises failed."
    )
    if arguments.json:
        rows = [
            {"promise": row.name, "ok": row.error is None, "error": row.error} for row in results
        ]
        print(json.dumps({"ok": not failed, "summary": summary, "promises": rows}))
    else:
        for row in results:
            print(
                f"{'PASS' if row.error is None else 'FAIL'}  {row.name}"
                + (f": {row.error}" if row.error else "")
            )
        print(summary)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
