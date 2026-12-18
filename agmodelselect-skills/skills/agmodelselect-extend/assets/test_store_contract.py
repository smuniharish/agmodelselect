"""Pytest entry point for the MetadataStore contract.

Copy next to the project's store and change the ``create_store`` import to
the project's factory. Each promise runs as its own test.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from store_contract import PROMISES, StoreFactory, check_promise
from store_template import create_store

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


@pytest.mark.parametrize("promise", PROMISES, ids=lambda promise: promise.__name__)
def test_store_contract(promise: Callable[[StoreFactory, Path], None], tmp_path: Path) -> None:
    check_promise(promise, create_store, tmp_path)
