import gc
import weakref

import pytest
from pydantic import ValidationError

from agmodelselect import (
    AGModelSelectError,
    ErrorCode,
    Lifecycle,
    LLMProfile,
    ModelFilter,
    ModelGetRequest,
    ModelKey,
    ModelListRequest,
    ModelRegistrationRequest,
    ModelSelectionRequest,
    ModelUnregistrationRequest,
    ModelUpdateRequest,
    SelectableLLM,
)


class Local(SelectableLLM):
    def __init__(self, profile: LLMProfile, model: object) -> None:
        self._profile = profile
        self._model = model

    @property
    def profile(self) -> LLMProfile:
        return self._profile

    @property
    def model(self) -> object:
        return self._model


def test_registration_modes_and_exact_reference(runtime, profile):
    model = object()
    adapter = Local(profile, model)
    with pytest.raises(ValidationError, match="cannot be combined"):
        ModelRegistrationRequest(candidate=adapter, profile=profile, model=model)
    registered = runtime.register(ModelRegistrationRequest(candidate=adapter))
    assert registered.model is model
    assert runtime.get(ModelGetRequest(key=profile.key)).model is model
    decision = runtime.select(ModelSelectionRequest())
    assert decision.selected is not None
    assert decision.selected.model is model
    bad = Local(profile, None)
    with pytest.raises(AGModelSelectError, match="Expected an LLMProfile"):
        runtime.register(ModelRegistrationRequest(candidate=bad))


def test_deployments_groups_lifecycle_and_exact_updates(runtime):
    west = LLMProfile(model_id="llm", name="West", version="v1", deployment="west", groups={"prod"})
    east = LLMProfile(
        model_id="llm", name="East", version="v1", deployment="east", groups={"prod"}, tags={"fast"}
    )
    preview = LLMProfile(model_id="llm", name="Preview", version="v2", groups={"dev"})
    for profile in west, east, preview:
        runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    with pytest.raises(AGModelSelectError) as duplicate:
        runtime.register(ModelRegistrationRequest(profile=west, model=object()))
    assert duplicate.value.info.code == ErrorCode.DUPLICATE
    models = runtime.list(ModelListRequest(filters=ModelFilter(groups={"prod"}), offset=1, limit=1))
    assert models.total == 2
    assert models.models[0].profile.key == west.key
    replacement = object()
    runtime.update(
        ModelUpdateRequest(profile=east, model=replacement, lifecycle=Lifecycle.DISABLED)
    )
    record = runtime.get(ModelGetRequest(key=east.key))
    assert record.model is replacement
    assert record.lifecycle == Lifecycle.DISABLED
    filters = ModelFilter(lifecycles={Lifecycle.DISABLED}, tags={"fast"})
    assert runtime.list(ModelListRequest(filters=filters)).models[0].profile.key == east.key
    assert (
        runtime.unregister(ModelUnregistrationRequest(key=east.key)).lifecycle
        == Lifecycle.UNREGISTERED
    )
    with pytest.raises(AGModelSelectError) as missing:
        runtime.get(ModelGetRequest(key=east.key))
    assert missing.value.info.code == ErrorCode.NOT_FOUND
    assert runtime.list(ModelListRequest()).total == 2
    with pytest.raises(AGModelSelectError, match="not registered"):
        runtime.update(ModelUpdateRequest(profile=LLMProfile(model_id="llm", name="Other")))


def test_detached_profiles_and_release_owned_reference(runtime):
    class Live:
        pass

    model = Live()
    ref = weakref.ref(model)
    profile = LLMProfile(model_id="live", name="Live", metadata={"audit": ["original"]})
    result = runtime.register(ModelRegistrationRequest(profile=profile, model=model))
    altered = result.profile
    altered.metadata["audit"] = "changed"
    profile.metadata["audit"] = "also changed"
    assert runtime.get(ModelGetRequest(key=profile.key)).profile.metadata == {"audit": ["original"]}
    del result, model
    assert ref() is not None
    runtime.unregister(ModelUnregistrationRequest(key=ModelKey(id="live")))
    gc.collect()
    assert ref() is None
