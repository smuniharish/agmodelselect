# Metric evaluators and event sinks

## MetricEvaluator

```python
from agmodelselect import EvaluationMetric, EvidenceSource, Metric, MetricRequest, MetricResult


class MeasuredLatency:
    def __init__(self, p50_ms: dict[str, float]) -> None:
        self._p50_ms = p50_ms  # loaded from monitoring outside selection

    def __call__(self, request: MetricRequest, /) -> MetricResult:
        value = self._p50_ms.get(request.model.descriptor.key.id)
        if value is None:
            return MetricResult(metrics=())
        return MetricResult(
            metrics=(
                EvaluationMetric(
                    metric=Metric.LATENCY,
                    value=value,
                    source=EvidenceSource.MEASURED,
                    task=request.requirements.task,
                    reference="p50 over the last 24h",
                ),
            )
        )


runtime = ModelRuntime(RuntimeConfig(evaluator=MeasuredLatency(snapshot)))
```

- The evaluator is called synchronously for every candidate in every
  `evaluate` and `select`; discovery does not call it. Read from a
  prefetched in-memory snapshot. Never call the network or the model.
- It receives deep copies of the record and requirements, never a live
  object.
- It returns at most 128 metrics. Return nothing for unknown values; never
  return zero.
- Its evidence is merged with the descriptor's. For each metric,
  task-scoped evidence beats generic, then `measured` beats `estimated`
  beats `declared`. On an exact tie, the evaluator wins.
- Units are fixed: quality in 0 to 1, cost in USD per invocation, latency
  in milliseconds, memory in megabytes.
- If it raises, the operation fails with `backend_failure`. If it returns
  anything other than `MetricResult`, or invalid evidence, the operation
  fails with `invalid_output`.

## EventSink

```python
from agmodelselect import Event, EventKind


class CountingSink:
    def __init__(self, counter) -> None:
        self._counter = counter  # e.g. a Prometheus Counter with labels

    def __call__(self, event: Event, /) -> None:
        self._counter.labels(kind=event.kind.value, error=event.error or "").inc()
```

- `Event(kind, key, count, error)` holds no prompts, outputs, metadata, or
  credentials. Do not enrich it with any.
- `EventKind` values: `model_registered`, `model_updated`,
  `model_unregistered`, `discovery_completed`, `evaluation_completed`,
  `selection_completed`, `execution_started`, `execution_completed`,
  `execution_failed`, `fallback_planned`, `fallback_used`,
  `health_state_changed`.
- The sink runs inline on the calling thread. Keep it fast: buffer or hand
  off to an exporter thread for network backends such as OpenTelemetry or
  Langfuse.
- Exceptions from the sink are logged and suppressed; they never change an
  operation's result.
- Every event is also logged at DEBUG on the `agmodelselect` logger.
