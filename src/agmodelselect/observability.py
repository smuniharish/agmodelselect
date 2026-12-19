"""Optional AGXAI observability for selection decisions.

Install with ``pip install "agmodelselect[observability]"``. Nothing in the core imports this
module. The recorder only reads a finished, immutable selection result, so it cannot change
eligibility, ranking, or the selected model.
"""

try:
    from agxai import (
        Decision,
        DecisionFactorInput,
        DecisionInput,
        DecisionType,
        EvidenceInput,
        SourceReferenceInput,
        XAIRuntime,
    )
except ImportError as error:
    raise ImportError(
        "AGXAI observability requires the optional extra: "
        'pip install "agmodelselect[observability]"'
    ) from error

from ._types import Contract
from .contracts import CandidateScore, ModelEvaluationResult, ModelSelectionResult
from .profile import ModelKey

_NO_SELECTION = "no_eligible_deployment"


class SelectionTraceRequest(Contract):
    """Record a selection result in the AGXAI run that is active in the current context."""

    result: ModelSelectionResult


def _action(key: ModelKey) -> str:
    return "/".join((key.id, key.version or "", key.deployment or ""))


def _ranked(candidate: CandidateScore) -> EvidenceInput:
    evaluation = candidate.evaluation
    return EvidenceInput(
        evidence_type="model_ranking",
        summary=candidate.explanation,
        source=SourceReferenceInput(
            source_id=_action(evaluation.key), source_type="agmodelselect.deployment"
        ),
        metadata={
            "rank": candidate.rank,
            "score": candidate.score,
            "known_weight": candidate.known_weight,
            "contributions": [item.model_dump(mode="json") for item in candidate.contributions],
            "feedback": (
                candidate.feedback.model_dump(mode="json") if candidate.feedback else None
            ),
            "freshness": [item.model_dump(mode="json") for item in evaluation.evidence.freshness],
            "checks": [item.model_dump(mode="json") for item in evaluation.checks],
        },
    )


def _rejected(evaluation: ModelEvaluationResult) -> EvidenceInput:
    return EvidenceInput(
        evidence_type="model_eligibility",
        summary="Rejected before ranking.",
        source=SourceReferenceInput(
            source_id=_action(evaluation.key), source_type="agmodelselect.deployment"
        ),
        metadata={
            "rejections": [item.model_dump(mode="json") for item in evaluation.rejections],
            "freshness": [item.model_dump(mode="json") for item in evaluation.evidence.freshness],
        },
    )


class AGXAISelectionRecorder:
    """Record selection results as AGXAI evidence and decisions.

    Call `record` inside an instrumented AGXAI call or ``XAIRuntime.activate_run``. AGXAI
    failures are handled by the runtime's own failure mode; nothing is suppressed here.
    """

    def __init__(self, runtime: XAIRuntime) -> None:
        self._runtime = runtime

    async def record(self, request: SelectionTraceRequest) -> Decision:
        """Record one evidence item per candidate and the routing decision that used them."""
        result = request.result
        ranked = (
            *((result.selected,) if result.selected is not None else ()),
            *result.alternatives,
        )
        evidence = [await self._runtime.record_evidence(_ranked(item)) for item in ranked]
        evidence += [
            await self._runtime.record_evidence(_rejected(item)) for item in result.rejected
        ]
        selected = result.selected
        return await self._runtime.record_decision(
            DecisionInput(
                selected_action=_action(selected.evaluation.key) if selected else _NO_SELECTION,
                decision_type=DecisionType.ROUTING if selected else DecisionType.REJECTION,
                candidate_actions=tuple(_action(item.evaluation.key) for item in ranked)
                or (_NO_SELECTION,),
                evidence_ids=tuple(item.id for item in evidence),
                factors=tuple(
                    DecisionFactorInput(name=item.dimension, value=item.utility, weight=item.weight)
                    for item in (selected.contributions if selected else ())
                ),
                policy_references=(result.custom_policy,) if result.custom_policy else (),
                metadata={
                    "task": result.task,
                    "strategy": result.strategy.value,
                    "evaluated_at": result.evaluated_at.isoformat(),
                    "feedback_influenced": result.feedback_influenced,
                    "explanation": result.explanation,
                },
            )
        )
