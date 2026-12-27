"""Configure Feedback Manager's LearnWeave bridge to learn from reported execution outcomes.

Learning is never automatic. To turn outcomes into governed LearnWeave experiences, build an
`OutcomeLearning` with `outcome_learning` and pass its ``scope_resolver`` and ``mapper`` to
Feedback Manager's ``LearnWeaveFeedbackBridgeConfig``, then subscribe the bridge to the
manager given to ``RegistrySettings``. Subscribed to a ``TenantFeedbackManager``, the bridge
receives only that tenant's outcomes; subscribed to the base ``FeedbackManager``, it learns each
outcome in the tenant recorded on it. You own the LearnWeave instance, its governance, and the
subscription. Importing ``agmodelselect`` does not load this module.

Both parts are Feedback Manager's own ``TemplateScopeResolver`` and
``StructuredExperienceMapper``, configured for AGModelSelect outcomes. Each task is learned in
its own namespace, so one task's outcomes never teach another; selection records and other
feedback are quarantined. Every experience keeps Feedback Manager's provenance, and its
``subject`` is the outcome's Feedback Manager target ID, ``{model}/{version}/{deployment}/{task}``
with empty segments for absent parts. Feedback Manager retracts the experience when the outcome
is retracted, cancelled, or expired.

Selection never reads what was learned: eligibility and ranking use only registered evidence
and the exact-task history loaded with ``load_history``. Read reviewed knowledge with Feedback
Manager's ``LearnedKnowledgeReader`` when people or downstream tools need it.
"""

from dataclasses import dataclass
from typing import Annotated

from feedback_manager.learning import (
    StructuredExperienceMapper,
    StructuredExperienceMapperConfig,
    TemplateScopeResolver,
    TemplateScopeResolverConfig,
)
from pydantic import Field

from ._types import Contract, Identifier
from .feedback import _OUTCOME_TYPE


class OutcomeLearningConfig(Contract):
    """Where outcomes are learned: ``tenant_id`` and a base ``namespace`` in LearnWeave.

    ``tenant_id`` is used for outcomes recorded without a tenant; an outcome recorded through a
    ``TenantFeedbackManager`` is learned in its own tenant. An outcome for task ``chat`` is
    learned in ``{namespace}:task:chat``; an outcome without a task in ``{namespace}:untasked``.
    Outcomes whose task contains ``:`` or whose namespace would exceed 128 characters are
    quarantined.
    """

    tenant_id: Identifier
    namespace: Annotated[Identifier, Field(max_length=64)] = "agmodelselect"


@dataclass(frozen=True, slots=True, kw_only=True)
class OutcomeLearning:
    """The bridge collaborators that learn from AGModelSelect outcomes."""

    scope_resolver: TemplateScopeResolver
    mapper: StructuredExperienceMapper


def outcome_learning(config: OutcomeLearningConfig) -> OutcomeLearning:
    """Configure Feedback Manager's scope resolver and mapper for AGModelSelect outcomes.

    The mapper records the outcome from the record's category, ``quality``, ``confidence``,
    and ``latency_ms`` as metrics, and ``task``, ``source``, and ``selection_id`` as context
    attributes.
    """
    types = frozenset({_OUTCOME_TYPE})
    return OutcomeLearning(
        scope_resolver=TemplateScopeResolver(
            TemplateScopeResolverConfig(
                namespace=config.namespace,
                template="{namespace}:task:{payload.task}",
                default_tenant=config.tenant_id,
                feedback_types=types,
                fallback_namespace=f"{config.namespace}:untasked",
            )
        ),
        mapper=StructuredExperienceMapper(
            StructuredExperienceMapperConfig(
                feedback_types=types,
                metric_fields={"quality": None, "confidence": None, "latency_ms": "ms"},
                attribute_fields=frozenset({"task", "source", "selection_id"}),
            )
        ),
    )
