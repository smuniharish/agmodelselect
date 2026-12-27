"""Scope reported execution outcomes for LearnWeave learning through Feedback Manager.

Learning is never automatic. To turn outcomes into governed LearnWeave experiences, subscribe
Feedback Manager's ``LearnWeaveFeedbackBridge`` to the ``FeedbackManager`` given to
``RegistrySettings``, configured with an `OutcomeScopeResolver` and an
`OutcomeExperienceMapper`; you own the LearnWeave instance, its governance, and the
subscription. Importing ``agmodelselect`` does not load this module.

The resolver admits only valid AGModelSelect outcomes and gives each task its own LearnWeave
namespace, so one task's outcomes never teach another. Selection records, other feedback, and
records whose category contradicts their outcome are quarantined. Feedback Manager keeps each
experience's provenance (the feedback ID and the deployment target) and retracts it when the
outcome is retracted, cancelled, or expired.

Nothing learned flows back into selection: eligibility and ranking read only registered
evidence and the exact-task history loaded with ``load_history``.
"""

from feedback_manager import FeedbackEvent
from feedback_manager.learning import (
    DefaultFeedbackExperienceMapper,
    FeedbackMapping,
    LearningDisposition,
    MapFeedbackRequest,
    ScopeResolver,
)
from learnweave import Scope
from pydantic import Field

from ._types import Contract, Identifier
from .feedback import _observation
from .history import ExecutionOutcome

_MAX_NAMESPACE = 128
# The default mapper reads a success from "summary" and a failure from "message".
_SIGNAL = {
    ExecutionOutcome.SUCCESS: {"summary": "Execution succeeded"},
    ExecutionOutcome.FAILURE: {"message": "Execution failed"},
}


class OutcomeScopeConfig(Contract):
    """Where outcomes are learned: ``tenant_id`` and a base ``namespace`` in LearnWeave.

    An outcome for task ``chat`` is learned in ``{namespace}:task:chat``; an outcome without a
    task in ``{namespace}:untasked``. Outcomes whose namespace would exceed 128 characters are
    quarantined.
    """

    tenant_id: Identifier
    namespace: Identifier = Field(default="agmodelselect", max_length=64)


class OutcomeScopeResolver(ScopeResolver):
    """Resolve each valid AGModelSelect outcome to its task's LearnWeave scope."""

    def __init__(self, config: OutcomeScopeConfig) -> None:
        self._config = config

    async def resolve(self, feedback: FeedbackEvent) -> Scope | None:
        """Return the outcome's task scope, or ``None`` to quarantine anything else."""
        outcome = _observation(feedback)
        if outcome is None:
            return None
        suffix = "untasked" if outcome.task is None else f"task:{outcome.task}"
        namespace = f"{self._config.namespace}:{suffix}"
        if len(namespace) > _MAX_NAMESPACE:
            return None
        return Scope(tenant_id=self._config.tenant_id, namespace=namespace)


class OutcomeExperienceMapper(DefaultFeedbackExperienceMapper):
    """Map each valid AGModelSelect outcome onto a LearnWeave success or failure experience.

    The experience keeps Feedback Manager's provenance: the feedback ID, the deployment
    target (model ID, version, deployment, and task), and the observation time. Anything that
    is not a valid outcome is ignored.
    """

    def map(self, request: MapFeedbackRequest) -> FeedbackMapping:
        """Map ``request.feedback``; the stored feedback itself is never changed."""
        outcome = _observation(request.feedback)
        if outcome is None:
            return FeedbackMapping(
                disposition=LearningDisposition.IGNORE, reason="not an AGModelSelect outcome"
            )
        signal = request.feedback.model_copy(update={"payload": _SIGNAL[outcome.outcome]})
        return super().map(request.model_copy(update={"feedback": signal}))
