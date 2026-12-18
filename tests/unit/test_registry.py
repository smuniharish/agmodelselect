import gc
import weakref
from typing import cast

import pytest
from pydantic import ValidationError

from agmodelselect import (
    AGModelSelectError,
    Category,
    ErrorCode,
    InMemoryMetadataStore,
    Lifecycle,
    ModelFilter,
    ModelGetRequest,
    ModelKey,
    ModelLifecycleRequest,
    ModelListRequest,
    ModelRegistrationRequest,
    ModelRuntime,
    ModelUnregistrationRequest,
    ModelUpdateRequest,
    RuntimeConfig,
    StorageSnapshotRequest,
    StorageWriteRequest,
)
from agmodelselect.errors import failure


def test_lifecycle_versions_filters_updates_and_unregister(descriptor, echo):
    runtime = ModelRuntime()
    key = descriptor.key
    other = descriptor.model_copy(update={"key": ModelKey(id=key.id, version="2")})
    assert (
        runtime.register(ModelRegistrationRequest(descriptor=other)).model.lifecycle
        == Lifecycle.REGISTERED
    )
    assert (
        runtime.register(
            ModelRegistrationRequest(descriptor=descriptor, model=echo)
        ).model.lifecycle
        == Lifecycle.VALIDATED
    )
    unchanged = runtime.transition(ModelLifecycleRequest(key=key, state=Lifecycle.VALIDATED))
    assert unchanged.previous == unchanged.model.lifecycle == Lifecycle.VALIDATED
    with pytest.raises(AGModelSelectError) as error:
        runtime.register(ModelRegistrationRequest(descriptor=descriptor))
    assert error.value.info.code == ErrorCode.DUPLICATE
    page = runtime.list(ModelListRequest(offset=1, limit=1))
    assert page.total == 2
    assert page.models[0].descriptor.key == other.key
    filtered = runtime.list(
        ModelListRequest(filters=ModelFilter(lifecycles={Lifecycle.REGISTERED}))
    )
    assert filtered.total == 1
    updated = descriptor.model_copy(update={"name": "New name"})
    assert runtime.update(ModelUpdateRequest(descriptor=updated)).execution_attached
    assert runtime.get(ModelGetRequest(key=key)).model.descriptor.name == "New name"
    runtime.transition(ModelLifecycleRequest(key=key, state=Lifecycle.DISABLED))
    with pytest.raises(AGModelSelectError) as invalid:
        runtime.transition(ModelLifecycleRequest(key=key, state=Lifecycle.AVAILABLE))
    assert invalid.value.info.code == ErrorCode.INVALID_TRANSITION
    runtime.update(ModelUpdateRequest(descriptor=updated, detach=True))
    with pytest.raises(AGModelSelectError):
        runtime.transition(ModelLifecycleRequest(key=key, state=Lifecycle.VALIDATED))
    assert (
        runtime.transition(ModelLifecycleRequest(key=key, state=Lifecycle.REGISTERED)).previous
        == Lifecycle.DISABLED
    )
    bad = descriptor.model_copy(update={"category": Category.EMBEDDING})
    with pytest.raises(AGModelSelectError, match="cannot change"):
        runtime.update(ModelUpdateRequest(descriptor=bad))
    assert (
        runtime.unregister(ModelUnregistrationRequest(key=key)).model.lifecycle
        == Lifecycle.UNREGISTERED
    )
    with pytest.raises(AGModelSelectError) as missing:
        runtime.get(ModelGetRequest(key=key))
    assert missing.value.info.code == ErrorCode.NOT_FOUND
    assert runtime.list(ModelListRequest()).total == 1


def test_metadata_snapshots_and_runtime_reattachment(descriptor, echo):
    store = InMemoryMetadataStore()
    runtime = ModelRuntime(RuntimeConfig(store=store))
    saved = runtime.register(ModelRegistrationRequest(descriptor=descriptor, model=echo))
    nested = cast("dict[str, list[str]]", saved.model.descriptor.metadata["nested"])
    nested["labels"].append("result mutation")
    descriptor.metadata["nested"]["labels"].append("input mutation")
    [stored] = store.snapshot(StorageSnapshotRequest())
    assert stored.model.descriptor.metadata == {"nested": {"labels": ["local"]}}
    assert "Echo object" not in stored.model_dump_json()
    with pytest.raises(AGModelSelectError) as conflict:
        store.write(StorageWriteRequest(key=descriptor.key, expected_revision="wrong"))
    assert conflict.value.info.code == ErrorCode.CONFLICT
    with pytest.raises(AGModelSelectError) as mismatch:
        store.write(StorageWriteRequest(key=ModelKey(id="other"), replacement=stored))
    assert mismatch.value.info.code == ErrorCode.INVALID_CONTRACT
    assert store.read(ModelGetRequest(key=ModelKey(id="other"))) is None
    restarted = ModelRuntime(RuntimeConfig(store=store))
    get = ModelGetRequest(key=descriptor.key)
    assert not restarted.get(get).execution_attached
    restarted.update(ModelUpdateRequest(descriptor=stored.model.descriptor, model=echo))
    assert restarted.get(get).execution_attached
    assert not runtime.get(get).execution_attached
    descriptor.metadata["object"] = object()
    with pytest.raises(ValidationError):
        runtime.update(ModelUpdateRequest(descriptor=descriptor))


def test_unregister_releases_owned_reference(descriptor, echo):
    model = type(echo)()
    ref = weakref.ref(model)
    runtime = ModelRuntime()
    runtime.register(ModelRegistrationRequest(descriptor=descriptor, model=model))
    del model
    assert ref() is not None
    runtime.unregister(ModelUnregistrationRequest(key=descriptor.key))
    gc.collect()
    assert ref() is None


def test_shared_store_removal_releases_other_runtime_references(descriptor, echo):
    store = InMemoryMetadataStore()
    owner = ModelRuntime(RuntimeConfig(store=store))
    model = type(echo)()
    ref = weakref.ref(model)
    owner.register(ModelRegistrationRequest(descriptor=descriptor, model=model))
    del model
    peer = ModelRuntime(RuntimeConfig(store=store))
    assert peer.list(ModelListRequest()).total == 1
    peer.unregister(ModelUnregistrationRequest(key=descriptor.key))
    assert ref() is not None
    assert owner.list(ModelListRequest()).total == 0
    gc.collect()
    assert ref() is None


def test_registration_rejects_incompatible_signature_without_probing(descriptor):
    class Broken:
        def generate(self, request, extra):
            raise AssertionError("Registration must not invoke inference")

    for model in (object(), Broken()):
        with pytest.raises(AGModelSelectError) as error:
            ModelRuntime().register(ModelRegistrationRequest(descriptor=descriptor, model=model))
        assert error.value.info.code == ErrorCode.INVALID_CONTRACT


class _UnreadableStore(InMemoryMetadataStore):
    def read(self, request):
        raise RuntimeError("credential-secret")


class _ConflictingStore(InMemoryMetadataStore):
    def write(self, request):
        raise failure(ErrorCode.CONFLICT, "credential-secret")


@pytest.mark.parametrize(
    ("store", "code"),
    [(_UnreadableStore, ErrorCode.BACKEND_FAILURE), (_ConflictingStore, ErrorCode.CONFLICT)],
)
def test_storage_backend_errors_do_not_leak_original_messages(descriptor, store, code):
    runtime = ModelRuntime(RuntimeConfig(store=store()))
    with pytest.raises(AGModelSelectError) as error:
        runtime.register(ModelRegistrationRequest(descriptor=descriptor))
    assert error.value.info.code == code
    assert "credential-secret" not in str(error.value)
