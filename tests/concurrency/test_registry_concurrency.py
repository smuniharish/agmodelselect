from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from agmodelselect import (
    AGModelSelect,
    AGModelSelectError,
    ErrorCode,
    ModelGetRequest,
    ModelListRequest,
    ModelRegistrationRequest,
    ModelUpdateRequest,
    RecordEvidenceRequest,
    RegistrySettings,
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


def test_concurrent_bounded_appends_keep_the_newest_records(profile, observed):
    limit, workers, per_worker = 25, 8, 20
    runtime = AGModelSelect(RegistrySettings(max_evidence_records=limit))
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    barrier = Barrier(workers)

    def append(worker):
        barrier.wait(timeout=5)
        receipts = []
        for step in range(per_worker):
            minute = step * workers + worker
            receipts.append(
                runtime.record_evidence(
                    RecordEvidenceRequest(
                        key=profile.key,
                        evidence=TelemetryEvidence(
                            observed_at=observed + timedelta(minutes=minute),
                            reference="load",
                            input_tokens=minute,
                        ),
                    )
                )
            )
        return receipts

    with ThreadPoolExecutor(max_workers=workers) as pool:
        receipts = [item for batch in pool.map(append, range(workers)) for item in batch]
    total = workers * per_worker
    assert sum(item.evicted for item in receipts) == total - limit
    assert all(item.total <= limit for item in receipts)
    history = runtime.get(ModelGetRequest(key=profile.key)).evidence
    assert [item.input_tokens for item in history if isinstance(item, TelemetryEvidence)] == list(
        range(total - limit, total)
    )


def test_revision_checked_updates_allow_one_writer_per_revision(runtime, profile):
    runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    workers = 8
    barrier = Barrier(workers)

    def update(_worker):
        barrier.wait(timeout=5)
        try:
            runtime.update(ModelUpdateRequest(profile=profile, expected_revision=1))
        except AGModelSelectError as error:
            return error.info.code
        return None

    with ThreadPoolExecutor(max_workers=workers) as pool:
        outcomes = list(pool.map(update, range(workers)))
    assert outcomes.count(None) == 1
    assert outcomes.count(ErrorCode.CONFLICT) == workers - 1
    assert runtime.get(ModelGetRequest(key=profile.key)).revision == 2
