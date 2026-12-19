from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from agmodelselect import (
    AGModelSelectError,
    ErrorCode,
    ModelGetRequest,
    ModelListRequest,
    ModelRegistrationRequest,
    ModelUpdateRequest,
    RecordEvidenceRequest,
    TelemetryEvidence,
)


def test_concurrent_registration_updates_and_observations(runtime, profile, observed):
    participants = 8
    barrier = Barrier(participants)
    model = object()

    def register(_):
        barrier.wait(timeout=5)
        try:
            runtime.register(ModelRegistrationRequest(profile=profile, model=model))
        except AGModelSelectError as error:
            return error.info.code
        return None

    def update(index):
        for _ in range(10):
            row = runtime.get(ModelGetRequest(key=profile.key))
            assert row.model is model
            assert row.profile.metadata.get("name", row.profile.name) == row.profile.name
            runtime.update(
                ModelUpdateRequest(
                    profile=profile.model_copy(
                        update={"name": str(index), "metadata": {"name": str(index)}}
                    ),
                )
            )
            runtime.record_evidence(
                RecordEvidenceRequest(
                    key=profile.key,
                    evidence=TelemetryEvidence(
                        observed_at=observed, reference=f"worker-{index}", input_tokens=index
                    ),
                )
            )

    with ThreadPoolExecutor(max_workers=participants) as pool:
        statuses = list(pool.map(register, range(participants)))
        list(pool.map(update, range(participants)))
    assert statuses.count(None) == 1
    assert statuses.count(ErrorCode.DUPLICATE) == participants - 1
    assert runtime.list(ModelListRequest()).total == 1
    assert len(runtime.get(ModelGetRequest(key=profile.key)).evidence) == 10 * participants
