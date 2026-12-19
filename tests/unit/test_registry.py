import gc
import weakref
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from agmodelselect import (
    AGModelSelect,
    AGModelSelectError,
    BenchmarkEvidence,
    ErrorCode,
    EvidenceAdmissionPolicy,
    EvidenceAdmissionRequest,
    EvidenceSource,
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
    RecordEvidenceRequest,
    RefreshRequest,
    RegistrySettings,
    SelectableLLM,
    TelemetryEvidence,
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


def _telemetry(minute, reference="app"):
    return TelemetryEvidence(
        observed_at=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=minute),
        reference=reference,
        input_tokens=minute,
    )


def _minutes(runtime, key):
    history = runtime.get(ModelGetRequest(key=key)).evidence
    assert all(isinstance(item, TelemetryEvidence) for item in history)
    return [item.input_tokens for item in history if isinstance(item, TelemetryEvidence)]


def test_evidence_retention_keeps_newest_records_in_order(profile):
    runtime = AGModelSelect(RegistrySettings(max_evidence_records=3))
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))

    def receipt(*minutes):
        result = runtime.refresh(
            RefreshRequest(key=profile.key, evidence=tuple(_telemetry(m) for m in minutes))
        )
        return result.appended, result.evicted, result.total

    assert receipt(2, 1) == (2, 0, 2)
    assert receipt(3) == (1, 0, 3)
    assert receipt(4) == (1, 1, 3)
    assert _minutes(runtime, profile.key) == [2, 3, 4]
    assert receipt(0) == (1, 1, 3)
    assert _minutes(runtime, profile.key) == [2, 3, 4]
    assert receipt(9, 5, 8, 6, 7) == (5, 5, 3)
    assert _minutes(runtime, profile.key) == [7, 8, 9]
    single = runtime.record_evidence(
        RecordEvidenceRequest(key=profile.key, evidence=_telemetry(10))
    )
    assert (single.appended, single.evicted, single.total) == (1, 1, 3)
    assert _minutes(runtime, profile.key) == [8, 9, 10]


def test_default_retention_is_one_thousand_records(runtime, profile):
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    batch = tuple(_telemetry(minute) for minute in range(1_001))
    receipt = runtime.refresh(RefreshRequest(key=profile.key, evidence=batch))
    assert (receipt.evicted, receipt.total) == (1, 1_000)
    assert _minutes(runtime, profile.key)[0] == 1


def test_failed_batches_leave_bounded_history_unchanged(profile):
    runtime = AGModelSelect(RegistrySettings(max_evidence_records=2))
    versioned = profile.model_copy(update={"version": "v1"})
    runtime.register(ModelRegistrationRequest(profile=versioned, model=object()))
    runtime.refresh(RefreshRequest(key=versioned.key, evidence=(_telemetry(1), _telemetry(2))))
    mismatch = BenchmarkEvidence(
        benchmark="suite",
        task="coding",
        score=1,
        source=EvidenceSource.MEASURED,
        model_version="v2",
        observed_at=datetime(2026, 1, 2, tzinfo=UTC),
        reference="lab",
    )
    with pytest.raises(AGModelSelectError) as error:
        runtime.refresh(RefreshRequest(key=versioned.key, evidence=(_telemetry(3), mismatch)))
    assert error.value.info.code == ErrorCode.INVALID_CONTRACT
    with pytest.raises(ValidationError):
        RefreshRequest.model_validate(
            {"key": versioned.key, "evidence": [_telemetry(4), {"kind": "telemetry"}]}
        )
    assert _minutes(runtime, versioned.key) == [1, 2]


def test_unregistration_releases_evidence(runtime, profile):
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    runtime.record_evidence(RecordEvidenceRequest(key=profile.key, evidence=_telemetry(1)))
    runtime.unregister(ModelUnregistrationRequest(key=profile.key))
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    assert runtime.get(ModelGetRequest(key=profile.key)).evidence == ()


def _code(call):
    with pytest.raises(AGModelSelectError) as error:
        call()
    return error.value.info.code


def test_revisions_guard_updates_and_unregistration(runtime, profile):
    assert runtime.register(ModelRegistrationRequest(profile=profile, model=object())).revision == 1
    first = runtime.update(ModelUpdateRequest(profile=profile, expected_revision=1))
    assert first.revision == 2
    stale = ModelUpdateRequest(profile=profile, lifecycle=Lifecycle.DISABLED, expected_revision=1)
    assert _code(lambda: runtime.update(stale)) == ErrorCode.CONFLICT
    assert runtime.get(ModelGetRequest(key=profile.key)).lifecycle == Lifecycle.REGISTERED
    runtime.record_evidence(RecordEvidenceRequest(key=profile.key, evidence=_telemetry(1)))
    assert runtime.list(ModelListRequest()).models[0].revision == 2
    assert runtime.update(ModelUpdateRequest(profile=profile)).revision == 3
    removal = ModelUnregistrationRequest(key=profile.key, expected_revision=2)
    assert _code(lambda: runtime.unregister(removal)) == ErrorCode.CONFLICT
    removed = runtime.unregister(removal.model_copy(update={"expected_revision": 3}))
    assert (removed.lifecycle, removed.revision) == (Lifecycle.UNREGISTERED, 3)
    with pytest.raises(ValidationError):
        ModelUpdateRequest(profile=profile, expected_revision=0)


def test_registry_bounds_the_number_of_deployments():
    runtime = AGModelSelect(RegistrySettings(max_models=2))
    profiles = [LLMProfile(model_id=f"m{index}", name="M") for index in range(3)]
    for item in profiles[:2]:
        runtime.register(ModelRegistrationRequest(profile=item, model=object()))
    third = ModelRegistrationRequest(profile=profiles[2], model=object())
    assert _code(lambda: runtime.register(third)) == ErrorCode.LIMIT_EXCEEDED
    duplicate = ModelRegistrationRequest(profile=profiles[0], model=object())
    assert _code(lambda: runtime.register(duplicate)) == ErrorCode.DUPLICATE
    runtime.unregister(ModelUnregistrationRequest(key=profiles[0].key))
    assert runtime.register(third).profile == profiles[2]


def test_evidence_admission_policy_vets_batches_atomically(profile):
    seen = []

    def trusted(request: EvidenceAdmissionRequest) -> bool:
        seen.append(request.key)
        request.evidence[0].metadata["tampered"] = True
        return all(item.reference == "trusted" for item in request.evidence)

    policy = EvidenceAdmissionPolicy(id="trusted-references", check=trusted)
    runtime = AGModelSelect(RegistrySettings(evidence_admission=policy))
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    runtime.refresh(RefreshRequest(key=profile.key, evidence=(_telemetry(1, "trusted"),)))
    batch = RefreshRequest(key=profile.key, evidence=(_telemetry(2, "trusted"), _telemetry(3)))
    assert _code(lambda: runtime.refresh(batch)) == ErrorCode.ADMISSION_DENIED
    history = runtime.get(ModelGetRequest(key=profile.key)).evidence
    assert [item.reference for item in history] == ["trusted"]
    assert history[0].metadata == {}
    missing = RecordEvidenceRequest(key=ModelKey(id="missing"), evidence=_telemetry(4))
    assert _code(lambda: runtime.record_evidence(missing)) == ErrorCode.NOT_FOUND
    assert seen == [profile.key, profile.key]


def test_evidence_admission_must_return_a_boolean(profile):
    policy = EvidenceAdmissionPolicy.model_validate({"id": "broken", "check": lambda _r: "yes"})
    runtime = AGModelSelect(RegistrySettings(evidence_admission=policy))
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    request = RecordEvidenceRequest(key=profile.key, evidence=_telemetry(1))
    assert _code(lambda: runtime.record_evidence(request)) == ErrorCode.INVALID_OUTPUT
    assert runtime.get(ModelGetRequest(key=profile.key)).evidence == ()
