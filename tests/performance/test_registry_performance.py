from statistics import median
from time import perf_counter

import pytest

from agmodelselect import (
    AGModelSelect,
    Capability,
    LLMProfile,
    LLMRequirements,
    ModelDiscoveryRequest,
    ModelRegistrationRequest,
    ModelSelectionRequest,
)


@pytest.mark.benchmark
@pytest.mark.parametrize("size", [1_000, 10_000])
def test_discovery_and_selection_benchmark(size):
    runtime = AGModelSelect()
    start = perf_counter()
    for index in range(size):
        profile = LLMProfile(
            model_id=f"model-{index:05}",
            name=f"Model {index:05}",
            capabilities=(Capability(id="coding"),) if index % 2 == 0 else (),
        )
        runtime.register(ModelRegistrationRequest(profile=profile, model=object()))
    registration_ms = (perf_counter() - start) * 1_000
    requirements = LLMRequirements(capabilities={"coding"})
    discover = ModelDiscoveryRequest(requirements=requirements, limit=25)
    select = ModelSelectionRequest(requirements=requirements)
    discovery_times, selection_times = [], []
    for _ in range(5):
        start = perf_counter()
        discovery = runtime.discover(discover)
        discovery_times.append(perf_counter() - start)
        assert discovery.total == size // 2
        assert len(discovery.matches) == 25
        start = perf_counter()
        decision = runtime.select(select)
        selection_times.append(perf_counter() - start)
        assert decision.selected is not None
        assert decision.selected.key.id == "model-00000"
        assert len(decision.alternatives) + 1 == len(decision.rejected) == size // 2
    print(
        f"n={size}: register={registration_ms:.1f} ms, "
        f"median_discover={median(discovery_times) * 1_000:.1f} ms, "
        f"median_select={median(selection_times) * 1_000:.1f} ms"
    )
