"""Executable contract for agmodelselect MetadataStore implementations.

A factory takes a directory and returns a store kept there. Calling the
factory twice with the same directory must open the same durable data;
that is how the restart promise is checked. Each promise gets a fresh
directory.

    from store_contract import run_contract
    failures = [row for row in run_contract(create_store) if row.error]
"""

from __future__ import annotations

import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agmodelselect import (
    AGModelSelectError,
    Category,
    ErrorCode,
    LanguageInput,
    LanguageOutput,
    MetadataStore,
    ModelDescriptor,
    ModelExecutionRequest,
    ModelGetRequest,
    ModelKey,
    ModelRecord,
    ModelRegistrationRequest,
    ModelRuntime,
    ModelUpdateRequest,
    RuntimeConfig,
    StorageSnapshotRequest,
    StorageWriteRequest,
    StoredModel,
)
from agmodelselect import Lifecycle as _Lifecycle

StoreFactory = Callable[[Path], MetadataStore]


@dataclass(frozen=True)
class PromiseResult:
    """Outcome of one promise; ``error`` is ``None`` when it held."""

    name: str
    error: str | None


def _record(key: ModelKey, revision: str, note: str = "a") -> StoredModel:
    descriptor = ModelDescriptor(
        key=key, name=key.id, category=Category.LANGUAGE, metadata={"note": note}
    )
    return StoredModel(
        model=ModelRecord(descriptor=descriptor, lifecycle=_Lifecycle.REGISTERED),
        revision=revision,
    )


def _write(
    store: MetadataStore,
    key: ModelKey,
    expected: str | None,
    replacement: StoredModel | None,
) -> None:
    store.write(StorageWriteRequest(key=key, expected_revision=expected, replacement=replacement))


def _raises(code: ErrorCode, action: Callable[[], object]) -> None:
    # The contract also runs outside pytest (check_store.py), so no pytest.raises.
    try:
        action()
    except AGModelSelectError as exc:
        actual = exc.info.code
    else:
        raise AssertionError(f"expected AGModelSelectError({code.value})")
    if actual != code:
        raise AssertionError(f"expected {code.value}, got {actual.value}")


KEY = ModelKey(id="contract-model")


def missing_record_reads_none(factory: StoreFactory, location: Path) -> None:
    store = factory(location)
    assert store.read(ModelGetRequest(key=KEY)) is None
    assert store.snapshot(StorageSnapshotRequest()) == ()


def create_then_read_round_trips(factory: StoreFactory, location: Path) -> None:
    store = factory(location)
    record = _record(KEY, "r1")
    _write(store, KEY, None, record)
    assert store.read(ModelGetRequest(key=KEY)) == record


def create_over_existing_conflicts(factory: StoreFactory, location: Path) -> None:
    store = factory(location)
    _write(store, KEY, None, _record(KEY, "r1"))
    _raises(ErrorCode.CONFLICT, lambda: _write(store, KEY, None, _record(KEY, "r2")))


def stale_revision_conflicts_and_changes_nothing(factory: StoreFactory, location: Path) -> None:
    store = factory(location)
    original = _record(KEY, "r1")
    _write(store, KEY, None, original)
    _raises(ErrorCode.CONFLICT, lambda: _write(store, KEY, "stale", _record(KEY, "r2", "b")))
    _raises(ErrorCode.CONFLICT, lambda: _write(store, KEY, "stale", None))
    assert store.read(ModelGetRequest(key=KEY)) == original


def matching_revision_replaces_and_deletes(factory: StoreFactory, location: Path) -> None:
    store = factory(location)
    _write(store, KEY, None, _record(KEY, "r1"))
    updated = _record(KEY, "r2", "b")
    _write(store, KEY, "r1", updated)
    assert store.read(ModelGetRequest(key=KEY)) == updated
    _write(store, KEY, "r2", None)
    assert store.read(ModelGetRequest(key=KEY)) is None


def mismatched_replacement_key_is_rejected(factory: StoreFactory, location: Path) -> None:
    store = factory(location)
    other = _record(ModelKey(id="other-model"), "r1")
    _raises(ErrorCode.INVALID_CONTRACT, lambda: _write(store, KEY, None, other))
    assert store.read(ModelGetRequest(key=KEY)) is None


def versions_are_distinct_keys(factory: StoreFactory, location: Path) -> None:
    store = factory(location)
    versioned = ModelKey(id=KEY.id, version="2")
    _write(store, KEY, None, _record(KEY, "r1"))
    _write(store, versioned, None, _record(versioned, "r2"))
    read = store.read(ModelGetRequest(key=versioned))
    assert read is not None
    assert read.revision == "r2"
    keys = {row.model.descriptor.key for row in store.snapshot(StorageSnapshotRequest())}
    assert keys == {KEY, versioned}


def reads_are_detached_copies(factory: StoreFactory, location: Path) -> None:
    store = factory(location)
    _write(store, KEY, None, _record(KEY, "r1"))
    for row in (
        store.read(ModelGetRequest(key=KEY)),
        store.snapshot(StorageSnapshotRequest())[0],
    ):
        assert row is not None
        metadata: dict[str, Any] = row.model.descriptor.metadata
        metadata["note"] = "mutated"
    fresh = store.read(ModelGetRequest(key=KEY))
    assert fresh is not None
    assert fresh.model.descriptor.metadata == {"note": "a"}


def concurrent_creates_have_one_winner(factory: StoreFactory, location: Path) -> None:
    store = factory(location)
    writers = 8
    barrier = threading.Barrier(writers)
    outcomes: list[str] = []
    lock = threading.Lock()

    def create(index: int) -> None:
        barrier.wait()
        try:
            _write(store, KEY, None, _record(KEY, f"r{index}"))
            outcome = "ok"
        except AGModelSelectError as exc:
            outcome = exc.info.code.value
        with lock:
            outcomes.append(outcome)

    threads = [threading.Thread(target=create, args=(index,)) for index in range(writers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(outcomes) == ["conflict"] * (writers - 1) + ["ok"], outcomes


def restart_keeps_metadata_but_not_runtime_objects(factory: StoreFactory, location: Path) -> None:
    class Echo:
        def generate(self, request: LanguageInput) -> LanguageOutput:
            return LanguageOutput(text=request.prompt)

    descriptor = ModelDescriptor(key=KEY, name="echo", category=Category.LANGUAGE)
    before = ModelRuntime(RuntimeConfig(store=factory(location)))
    before.register(ModelRegistrationRequest(descriptor=descriptor, model=Echo()))

    after = ModelRuntime(RuntimeConfig(store=factory(location)))
    restored = after.get(ModelGetRequest(key=KEY))
    assert restored.model.descriptor == descriptor
    assert restored.execution_attached is False
    after.update(ModelUpdateRequest(descriptor=restored.model.descriptor, model=Echo()))
    result = after.execute(ModelExecutionRequest(key=KEY, input=LanguageInput(prompt="hi")))
    assert isinstance(result.output, LanguageOutput)
    assert result.output.text == "hi"


PROMISES: tuple[Callable[[StoreFactory, Path], None], ...] = (
    missing_record_reads_none,
    create_then_read_round_trips,
    create_over_existing_conflicts,
    stale_revision_conflicts_and_changes_nothing,
    matching_revision_replaces_and_deletes,
    mismatched_replacement_key_is_rejected,
    versions_are_distinct_keys,
    reads_are_detached_copies,
    concurrent_creates_have_one_winner,
    restart_keeps_metadata_but_not_runtime_objects,
)


def check_promise(
    promise: Callable[[StoreFactory, Path], None], factory: StoreFactory, location: Path
) -> None:
    """Run one promise, then close every store it opened that has ``close()``."""
    opened: list[MetadataStore] = []

    def tracked(path: Path) -> MetadataStore:
        store = factory(path)
        opened.append(store)
        return store

    try:
        promise(tracked, location)
    finally:
        for store in opened:
            close = getattr(store, "close", None)
            if callable(close):
                close()


def run_contract(factory: StoreFactory) -> list[PromiseResult]:
    """Check every promise against fresh storage and report each outcome."""
    results = []
    for promise in PROMISES:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            try:
                check_promise(promise, factory, Path(directory))
            except Exception as exc:
                detail = str(exc) or type(exc).__name__
                results.append(PromiseResult(promise.__name__, detail))
            else:
                results.append(PromiseResult(promise.__name__, None))
    return results
