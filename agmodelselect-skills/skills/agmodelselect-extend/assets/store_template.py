"""Store factory checked by ``scripts/check_store.py`` and ``test_store_contract.py``.

The factory below opens the built-in SQLite store, so the contract passes as
shipped. To add a database agmodelselect does not ship, subclass
``agmodelselect.MetadataStore`` and return it from ``create_store``. Start from
the built-in module closest to your database:

- ``agmodelselect.stores.postgres``: one conditional statement per write,
  checked by affected-row count. Fits SQL databases with a connection pool.
- ``agmodelselect.stores.sqlite``: one locked transaction that reads the
  revision, compares, then writes. Fits single-file or single-writer engines.
- ``agmodelselect.stores.redis``: one server-side script. Fits key-value
  stores with atomic scripts or transactions.

Keep the invariants: store ``StoredModel.model_dump_json()`` only, never live
objects, clients, or credentials; make ``write`` one atomic compare-and-swap
on ``revision``; parse fresh objects on every read; release connections in
``close``.

Run ``python scripts/check_store.py store_template:create_store --path assets``
to check a store against the contract.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agmodelselect.stores.sqlite import SQLiteMetadataStore, SQLiteStoreConfig

if TYPE_CHECKING:
    from pathlib import Path

    from agmodelselect import MetadataStore


def create_store(location: Path) -> MetadataStore:
    """Open the store kept under ``location``; the same location reopens the same data."""
    return SQLiteMetadataStore(SQLiteStoreConfig(path=location / "agmodelselect.sqlite3"))
