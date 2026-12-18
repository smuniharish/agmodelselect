import platform
from statistics import median
from time import perf_counter

import pytest
from support import present

from agmodelselect import (
    Capability,
    CapabilityRequirements,
    Category,
    EvaluationMetric,
    EvidenceSource,
    Metric,
    ModelDescriptor,
    ModelDiscoveryRequest,
    ModelFilter,
    ModelKey,
    ModelRegistrationRequest,
    ModelRequirements,
    ModelRuntime,
    ModelSelectionRequest,
)


@pytest.mark.benchmark
@pytest.mark.parametrize("size", [1_000, 10_000])
def test_discovery_and_selection_benchmark(size):
    runtime = ModelRuntime()
    start = perf_counter()
    for index in range(size):
        runtime.register(
            ModelRegistrationRequest(
                descriptor=ModelDescriptor(
                    key=ModelKey(id=f"model-{index:05}"),
                    name=f"Model {index:05}",
                    category=Category.LANGUAGE,
                    capabilities=(Capability(id="custom.text"),) if index % 2 == 0 else (),
                    metrics=(
                        EvaluationMetric(
                            metric=Metric.COST, value=index / size, source=EvidenceSource.ESTIMATED
                        ),
                    ),
                    metadata={"source": {"name": "local", "tags": ["benchmark"]}},
                )
            )
        )
    registration_ms = (perf_counter() - start) * 1_000
    filters = ModelFilter(capabilities=CapabilityRequirements(required={"custom.text"}))
    discovery_request = ModelDiscoveryRequest(filters=filters, limit=25)
    selection_request = ModelSelectionRequest(requirements=ModelRequirements(filters=filters))
    discovery_times, selection_times = [], []
    for _ in range(5):
        start = perf_counter()
        discovery = runtime.discover(discovery_request)
        discovery_times.append(perf_counter() - start)
        assert discovery.total == size // 2
        assert len(discovery.matches) == 25
        start = perf_counter()
        selection = runtime.select(selection_request)
        selection_times.append(perf_counter() - start)
        assert present(selection.selected).evaluation.model.descriptor.key.id == "model-00000"
        assert len(selection.alternatives) + 1 == len(selection.rejected) == size // 2
    print(
        f"{platform.system()} CPython {platform.python_version()} n={size}: "
        f"register_total={registration_ms:.1f} ms, "
        f"median_discover={median(discovery_times) * 1_000:.1f} ms, "
        f"median_select={median(selection_times) * 1_000:.1f} ms"
    )
