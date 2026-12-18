from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from agmodelselect import (
    AGModelSelectError,
    ErrorCode,
    ModelGetRequest,
    ModelListRequest,
    ModelRegistrationRequest,
    ModelRuntime,
    ModelUpdateRequest,
)


def test_only_one_concurrent_registration_and_no_torn_reads(descriptor, echo):
    runtime = ModelRuntime()
    participants = 8
    barrier = Barrier(participants)

    def register(_):
        barrier.wait(timeout=5)
        try:
            runtime.register(ModelRegistrationRequest(descriptor=descriptor, model=echo))
        except AGModelSelectError as error:
            return error.info.code
        return None

    def update(index):
        for _ in range(15):
            row = runtime.get(ModelGetRequest(key=descriptor.key))
            assert row.execution_attached
            assert (
                row.model.descriptor.metadata.get("name", row.model.descriptor.name)
                == row.model.descriptor.name
            )
            runtime.update(
                ModelUpdateRequest(
                    descriptor=descriptor.model_copy(
                        update={
                            "name": str(index),
                            "metadata": {"name": str(index)},
                        }
                    ),
                )
            )

    with ThreadPoolExecutor(max_workers=participants) as pool:
        statuses = list(pool.map(register, range(participants)))
        list(pool.map(update, range(participants)))
    assert statuses.count(None) == 1
    assert statuses.count(ErrorCode.DUPLICATE) == participants - 1
    assert runtime.list(ModelListRequest()).total == 1
