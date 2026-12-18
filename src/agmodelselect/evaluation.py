"""Evaluate eligibility and retain evidence without inferring absent metrics."""

from typing import Protocol

from pydantic import Field, ValidationError

from .contracts import (
    Contract,
    DecisionEvidence,
    EvaluationMetric,
    EvidenceSource,
    HardConstraints,
    Lifecycle,
    Metric,
    ModelEvaluationResult,
    ModelRecord,
    ModelRequirements,
    RejectionCode,
    RejectionReason,
)
from .discovery import capability_ids, filter_rejections
from .errors import ErrorCode, failure
from .registry import _BLOCKED, _Entry

_SOURCE_PRIORITY = {
    EvidenceSource.DECLARED: 0,
    EvidenceSource.ESTIMATED: 1,
    EvidenceSource.MEASURED: 2,
}


class MetricRequest(Contract):
    """Metadata passed to a custom metric evaluator."""

    model: ModelRecord
    requirements: ModelRequirements


class MetricResult(Contract):
    """Additional evidence supplied by a metric evaluator."""

    metrics: tuple[EvaluationMetric, ...] = Field(max_length=128)


class MetricEvaluator(Protocol):
    """Return trusted evidence; receives metadata, never a live model object."""

    def __call__(self, request: MetricRequest, /) -> MetricResult:
        """Return evidence for the requested model."""


def _resolve_metrics(
    entry: _Entry, requirements: ModelRequirements, evaluator: MetricEvaluator | None
) -> dict[Metric, EvaluationMetric]:
    evidence = entry.model.descriptor.metrics
    if evaluator is not None:
        try:
            result = evaluator(
                MetricRequest(
                    model=entry.model.model_copy(deep=True),
                    requirements=requirements.model_copy(deep=True),
                )
            )
        except Exception:
            raise failure(ErrorCode.BACKEND_FAILURE, "Metric evaluator failed") from None
        if not isinstance(result, MetricResult):
            raise failure(ErrorCode.INVALID_OUTPUT, "Metric evaluator must return MetricResult")
        try:
            evidence += MetricResult.model_validate(result.model_dump(warnings=False)).metrics
        except ValidationError:
            raise failure(
                ErrorCode.INVALID_OUTPUT, "Metric evaluator returned invalid evidence"
            ) from None
    best: dict[Metric, tuple[tuple[bool, int], EvaluationMetric]] = {}
    task = requirements.task
    for item in evidence:
        if (item.task is not None and item.task != task) or (
            item.source not in requirements.constraints.metric_sources
        ):
            continue
        priority = (item.task is not None, _SOURCE_PRIORITY[item.source])
        if item.metric not in best or priority >= best[item.metric][0]:
            best[item.metric] = (priority, item)
    return {metric: best[metric][1] for metric in Metric if metric in best}


def _base_constraints(entry: _Entry, constraints: HardConstraints) -> list[RejectionReason]:
    state = entry.model.lifecycle
    reasons: list[RejectionReason] = []
    if state in _BLOCKED:
        reasons.append(RejectionReason(code=RejectionCode.UNAVAILABLE, field="lifecycle"))
    elif constraints.require_healthy and state != Lifecycle.AVAILABLE:
        reasons.append(RejectionReason(code=RejectionCode.HEALTH, field="lifecycle"))
    if constraints.require_execution and not entry.executable:
        reasons.append(RejectionReason(code=RejectionCode.EXECUTION, field="execution"))
    reasons.extend(
        RejectionReason(code=RejectionCode.RESOURCE, field=resource)
        for resource in sorted(
            entry.model.descriptor.requires_resources - constraints.available_resources
        )
    )
    return reasons


def evaluate(
    entry: _Entry, requirements: ModelRequirements, evaluator: MetricEvaluator | None = None
) -> ModelEvaluationResult:
    """Evaluate one registry entry against requirements without invoking the model."""
    reasons = list(filter_rejections(entry.model, requirements.filters))
    limits = requirements.constraints
    reasons.extend(_base_constraints(entry, limits))
    metrics = _resolve_metrics(entry, requirements, evaluator)
    for metric, limit in (
        (Metric.QUALITY, limits.min_quality),
        (Metric.COST, limits.max_cost),
        (Metric.LATENCY, limits.max_latency),
        (Metric.MEMORY, limits.max_memory),
    ):
        if limit is None:
            continue
        item = metrics.get(metric)
        if item is None:
            reasons.append(RejectionReason(code=RejectionCode.UNKNOWN_METRIC, field=metric))
        elif item.value < limit if metric == Metric.QUALITY else item.value > limit:
            reasons.append(RejectionReason(code=RejectionCode.METRIC_LIMIT, field=metric))
    return ModelEvaluationResult(
        model=entry.model,
        evidence=DecisionEvidence(
            metrics=tuple(metrics.values()),
            unknown_metrics=frozenset(Metric) - metrics.keys(),
            matched_optional_capabilities=(
                requirements.filters.capabilities.optional & capability_ids(entry.model)
            ),
            execution_attached=entry.executable,
        ),
        rejections=tuple(reasons),
        eligible=not reasons,
    )
