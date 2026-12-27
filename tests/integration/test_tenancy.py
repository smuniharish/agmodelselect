"""Tenant isolation through Feedback Manager's ``TenantFeedbackManager``."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from feedback_manager import (
    ExecutionContext,
    FeedbackCategory,
    FeedbackIdRequest,
    FeedbackManager,
    FeedbackManagerConfig,
    FeedbackNotFoundError,
    FeedbackQuery,
    FeedbackSource,
    FeedbackTarget,
    FeedbackTargetType,
    FeedbackValidationError,
    SubmitFeedbackRequest,
    TenantScopeRequest,
)
from feedback_manager.learning import LearnWeaveFeedbackBridge, LearnWeaveFeedbackBridgeConfig
from feedback_manager.storage import InMemoryFeedbackStore
from hypothesis import given, settings
from hypothesis.strategies import lists, sampled_from
from learnweave import LearnWeave, Scope
from learnweave.experiences import ListExperiencesRequest

from agmodelselect import (
    FEEDBACK_TYPES,
    AGModelSelect,
    AGModelSelectError,
    ErrorCode,
    FeedbackHistoryRequest,
    HistoricalFeedback,
    LLMProfile,
    ModelKey,
    ModelRegistrationRequest,
    ModelSelectionRequest,
    OutcomeReportRequest,
    OutcomeRetractionRequest,
    RegistrySettings,
    SelectionRecordRequest,
)
from agmodelselect.learning import OutcomeLearningConfig, outcome_learning

NOW = datetime.now(UTC)
CHAT = ModelKey(id="chat")
STEADY = ModelKey(id="steady")


def _run(coroutine):
    return asyncio.run(coroutine)


def _base(store=None):
    return FeedbackManager(
        FeedbackManagerConfig(feedback_types=FEEDBACK_TYPES, store=store or InMemoryFeedbackStore())
    )


def _tenant(base, tenant_id):
    return base.for_tenant(TenantScopeRequest(tenant_id=tenant_id))


def _runtime(manager):
    runtime = AGModelSelect(RegistrySettings(feedback_manager=manager))
    for key in (CHAT, STEADY):
        runtime.register(
            ModelRegistrationRequest(profile=LLMProfile(model_id=key.id, name=key.id), model=key)
        )
    return runtime


def _report(key=CHAT, **fields):
    values = {"key": key, "task": "chat", "outcome": "success", "observed_at": NOW} | fields
    return OutcomeReportRequest.model_validate(values)


async def _history(runtime):
    return await runtime.load_history(FeedbackHistoryRequest(task="chat"))


def _ids(history):
    return {item.feedback_id for item in history.observations}


def test_tenants_with_identical_deployments_and_tasks_never_share_history():
    base = _base()
    alpha, beta = _runtime(_tenant(base, "alpha")), _runtime(_tenant(base, "beta"))
    unscoped = _runtime(base)

    async def scenario():
        # The same deployments, task, and idempotency keys, with opposite outcomes per tenant.
        reported = {"alpha": set(), "beta": set()}
        for number in range(3):
            for name, runtime, good, bad in (
                ("alpha", alpha, CHAT, STEADY),
                ("beta", beta, STEADY, CHAT),
            ):
                for key, outcome in ((good, "success"), (bad, "failure")):
                    receipt = await runtime.report_outcome(
                        _report(key, outcome=outcome, idempotency_key=f"{key.id}-{number}")
                    )
                    assert not receipt.replayed
                    reported[name].add(receipt.observation.feedback_id)
        await unscoped.report_outcome(_report(STEADY, outcome="failure"))
        return reported, await _history(alpha), await _history(beta), await _history(unscoped)

    reported, alpha_history, beta_history, unscoped_history = _run(scenario())
    assert _ids(alpha_history) == reported["alpha"]
    assert _ids(beta_history) == reported["beta"]
    # An unscoped manager reads only records written without a tenant.
    assert len(unscoped_history.observations) == 1
    assert not _ids(unscoped_history) & (reported["alpha"] | reported["beta"])
    for runtime, history, expected in (
        (alpha, alpha_history, CHAT),
        (beta, beta_history, STEADY),
    ):
        result = runtime.select(
            ModelSelectionRequest(task="chat", history=HistoricalFeedback(history=history))
        )
        assert result.selected is not None
        assert result.selected.model is expected


def test_submissions_carry_the_tenant_and_conflicting_tenants_are_refused():
    base = _base()
    alpha = _tenant(base, "alpha")
    runtime = _runtime(alpha)

    async def scenario():
        outcome = await runtime.report_outcome(_report())
        selection = await runtime.record_selection(
            SelectionRecordRequest(result=runtime.select(ModelSelectionRequest(task="chat")))
        )
        events = [
            await base.get(FeedbackIdRequest(feedback_id=feedback_id))
            for feedback_id in (outcome.observation.feedback_id, selection.feedback_id)
        ]
        contexts = [event.execution_context for event in events if event is not None]
        assert [context and context.tenant_id for context in contexts] == ["alpha"] * 2
        with pytest.raises(FeedbackValidationError, match="another tenant"):
            await alpha.submit(
                SubmitFeedbackRequest(
                    source=FeedbackSource.SYSTEM,
                    category=FeedbackCategory.COMPLETION,
                    feedback_type="agmodelselect.outcome",
                    target=FeedbackTarget(
                        type=FeedbackTargetType("agmodelselect.deployment"), id="chat///chat"
                    ),
                    payload=_report().model_dump(
                        mode="json", exclude={"idempotency_key", "observed_at"}
                    ),
                    execution_context=ExecutionContext(tenant_id="beta"),
                )
            )

    _run(scenario())


def test_no_tenant_can_retract_or_change_another_tenants_outcome():
    base = _base()
    alpha, beta = _tenant(base, "alpha"), _tenant(base, "beta")
    alpha_runtime, beta_runtime, unscoped = _runtime(alpha), _runtime(beta), _runtime(base)

    async def scenario():
        alpha_outcome = (await alpha_runtime.report_outcome(_report())).observation
        unscoped_outcome = (await unscoped.report_outcome(_report())).observation
        identifier = OutcomeRetractionRequest(feedback_id=alpha_outcome.feedback_id)
        for runtime in (beta_runtime, unscoped):
            with pytest.raises(AGModelSelectError) as missing:
                await runtime.retract_outcome(identifier)
            assert missing.value.info.code == ErrorCode.NOT_FOUND
        with pytest.raises(AGModelSelectError) as missing:
            await alpha_runtime.retract_outcome(
                OutcomeRetractionRequest(feedback_id=unscoped_outcome.feedback_id)
            )
        assert missing.value.info.code == ErrorCode.NOT_FOUND
        request = FeedbackIdRequest(feedback_id=alpha_outcome.feedback_id)
        with pytest.raises(FeedbackNotFoundError):
            await beta.expire(request)
        assert await beta.get(request) is None
        assert _ids(await _history(alpha_runtime)) == {alpha_outcome.feedback_id}
        await alpha_runtime.retract_outcome(identifier)
        assert _ids(await _history(alpha_runtime)) == set()
        assert _ids(await _history(unscoped)) == {unscoped_outcome.feedback_id}

    _run(scenario())


class _LeakyStore(InMemoryFeedbackStore):
    """A non-conforming custom store that ignores the tenant filter."""

    def __init__(self):
        super().__init__()
        self.leaking = False

    async def query_grouped(self, request):
        if self.leaking:
            unfiltered = FeedbackQuery(
                feedback_type=request.query.feedback_type,
                target_type=request.query.target_type,
                newest_first=True,
            )
            request = type(request)(
                target_ids=request.target_ids,
                query=unfiltered,
                limit_per_target=request.limit_per_target,
            )
        return await super().query_grouped(request)


def test_a_store_that_ignores_the_tenant_filter_cannot_leak_history():
    store = _LeakyStore()
    base = _base(store)
    alpha, beta, unscoped = (
        _runtime(_tenant(base, "alpha")),
        _runtime(_tenant(base, "beta")),
        _runtime(base),
    )

    async def scenario():
        await alpha.report_outcome(_report())
        store.leaking = True
        codes = []
        for runtime in (beta, unscoped):
            with pytest.raises(AGModelSelectError) as leaked:
                await _history(runtime)
            codes.append(leaked.value.info.code)
        return codes

    assert _run(scenario()) == [ErrorCode.FEEDBACK_UNAVAILABLE] * 2


def test_tenant_managers_must_register_the_feedback_types():
    unregistered = FeedbackManager(FeedbackManagerConfig())
    with pytest.raises(AGModelSelectError) as error:
        AGModelSelect(RegistrySettings(feedback_manager=_tenant(unregistered, "alpha")))
    assert error.value.info.code == ErrorCode.INVALID_CONTRACT


def _scope(tenant):
    return Scope(tenant_id=tenant, namespace="agmodelselect:task:chat")


def _bridge(learnweave):
    learning = outcome_learning(OutcomeLearningConfig(tenant_id="default"))
    return LearnWeaveFeedbackBridge(
        LearnWeaveFeedbackBridgeConfig(
            learnweave=learnweave,
            scope_resolver=learning.scope_resolver,
            mapper=learning.mapper,
        )
    )


def test_learning_keeps_each_tenants_outcomes_in_its_own_scope():
    async def scenario():
        async with LearnWeave() as learnweave:
            base = _base()
            alpha_manager, beta_manager = _tenant(base, "alpha"), _tenant(base, "beta")
            # Subscribed to one tenant only: other tenants' outcomes never reach it.
            alpha_manager.subscribe(_bridge(learnweave))
            alpha, beta = _runtime(alpha_manager), _runtime(beta_manager)
            kept = (await alpha.report_outcome(_report())).observation
            await beta.report_outcome(_report())
            await _runtime(base).report_outcome(_report())

            async def learned(tenant):
                listed = await learnweave.experiences.list(
                    ListExperiencesRequest(scope=_scope(tenant))
                )
                return [item.experience.external_id for item in listed]

            assert await learned("alpha") == [str(kept.feedback_id)]
            assert await learned("beta") == []
            assert await learned("default") == []
            await alpha.retract_outcome(OutcomeRetractionRequest(feedback_id=kept.feedback_id))
            assert await learned("alpha") == []

    _run(scenario())


def test_a_shared_bridge_learns_each_tenant_in_its_own_scope():
    async def scenario():
        async with LearnWeave() as learnweave:
            base = _base()
            base.subscribe(_bridge(learnweave))
            alpha, beta = _runtime(_tenant(base, "alpha")), _runtime(_tenant(base, "beta"))
            alpha_id = (await alpha.report_outcome(_report())).observation.feedback_id
            beta_id = (await beta.report_outcome(_report(outcome="failure"))).observation
            scopes = {}
            for tenant in ("alpha", "beta"):
                listed = await learnweave.experiences.list(
                    ListExperiencesRequest(scope=_scope(tenant))
                )
                scopes[tenant] = [item.experience.external_id for item in listed]
            return alpha_id, beta_id.feedback_id, scopes

    alpha_id, beta_id, scopes = _run(scenario())
    assert scopes == {"alpha": [str(alpha_id)], "beta": [str(beta_id)]}


@settings(max_examples=25, deadline=None)
@given(
    writes=lists(
        lists(sampled_from(["alpha", "beta", None]), min_size=1, max_size=3),
        min_size=1,
        max_size=8,
    ).map(lambda rows: [owner for row in rows for owner in row]),
    key=sampled_from([CHAT, STEADY]),
)
def test_every_scope_reads_exactly_its_own_outcomes(writes, key):
    base = _base()
    runtimes = {
        "alpha": _runtime(_tenant(base, "alpha")),
        "beta": _runtime(_tenant(base, "beta")),
        None: _runtime(base),
    }

    async def scenario():
        owned = {owner: set() for owner in runtimes}
        for number, owner in enumerate(writes):
            receipt = await runtimes[owner].report_outcome(
                _report(key, observed_at=NOW - timedelta(minutes=number))
            )
            owned[owner].add(receipt.observation.feedback_id)
        return owned, {owner: _ids(await _history(rt)) for owner, rt in runtimes.items()}

    owned, read = _run(scenario())
    assert read == owned
