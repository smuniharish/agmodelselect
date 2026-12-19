import asyncio
import importlib
import sys
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from agxai import DecisionType, StartRunRequest, XAIRuntime

from agmodelselect import (
    AGModelSelect,
    CustomPolicy,
    FeedbackHistory,
    HistoricalFeedback,
    LLMProfile,
    ModelKey,
    ModelRegistrationRequest,
    ModelSelectionRequest,
    OutcomeObservation,
)
from agmodelselect.observability import AGXAISelectionRecorder, SelectionTraceRequest

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _runtime():
    runtime = AGModelSelect()
    for model_id, availability in (("alpha", "available"), ("beta", "available")):
        runtime.register(
            ModelRegistrationRequest(
                profile=LLMProfile(model_id=model_id, name=model_id, availability=availability),
                model=object(),
            )
        )
    runtime.register(
        ModelRegistrationRequest(
            profile=LLMProfile(
                model_id="gamma", name="gamma", version="2", availability="unavailable"
            ),
            model=object(),
        )
    )
    return runtime


def _record(result):
    xai = XAIRuntime()

    async def scenario():
        run = await xai.start_run(StartRunRequest())
        with xai.activate_run(run):
            decision = await AGXAISelectionRecorder(xai).record(
                SelectionTraceRequest(result=result)
            )
        return run, decision

    return asyncio.run(scenario())


def test_selection_is_recorded_without_changing_the_result():
    history = FeedbackHistory(
        task="chat",
        retrieved_at=NOW,
        observations=tuple(
            OutcomeObservation(
                key=ModelKey(id=model_id),
                task="chat",
                outcome=outcome,
                observed_at=NOW - timedelta(minutes=1),
                feedback_id=UUID(int=offset + number),
            )
            for offset, model_id, outcome in ((0, "alpha", "failure"), (3, "beta", "success"))
            for number in range(3)
        ),
    )
    result = _runtime().select(
        ModelSelectionRequest(
            task="chat",
            evaluated_at=NOW,
            history=HistoricalFeedback(history=history),
            custom_policy=CustomPolicy(id="allow-all", check=lambda request: True),
        )
    )
    before = result.model_dump()
    run, decision = _record(result)
    assert result.model_dump() == before
    assert decision.selected_action == "beta//"
    assert decision.decision_type == DecisionType.ROUTING
    assert decision.candidate_actions == ("beta//", "alpha//")
    assert decision.policy_references == ("allow-all",)
    assert decision.metadata["feedback_influenced"] is True
    assert decision.metadata["task"] == "chat"
    evidence = {
        item.source.source_id: item.model_dump(mode="json") for item in run.evidence if item.source
    }
    assert set(evidence) == {"alpha//", "beta//", "gamma/2/"}
    assert evidence["alpha//"]["metadata"]["feedback"]["status"] == "used"
    assert evidence["beta//"]["metadata"]["feedback"]["utility"] == 1
    assert evidence["gamma/2/"]["evidence_type"] == "model_eligibility"
    assert evidence["gamma/2/"]["metadata"]["rejections"][0]["code"] == "unavailable"
    assert set(decision.evidence_ids) == {item.id for item in run.evidence}


def test_empty_selection_is_recorded_as_a_rejection():
    result = _runtime().select(
        ModelSelectionRequest(evaluated_at=NOW, filters={"tags": frozenset({"missing"})})
    )
    run, decision = _record(result)
    assert decision.selected_action == "no_eligible_deployment"
    assert decision.decision_type == DecisionType.REJECTION
    assert decision.candidate_actions == ("no_eligible_deployment",)
    assert decision.factors == ()
    assert decision.policy_references == ()
    assert {item.evidence_type for item in run.evidence} == {"model_eligibility"}
    assert len(run.evidence) == len(result.rejected) == 3


def test_recording_failures_propagate():
    result = _runtime().select(ModelSelectionRequest(evaluated_at=NOW))
    recorder = AGXAISelectionRecorder(XAIRuntime())
    with pytest.raises(RuntimeError):
        asyncio.run(recorder.record(SelectionTraceRequest(result=result)))


def test_missing_agxai_reports_the_extra(monkeypatch):
    monkeypatch.setitem(sys.modules, "agxai", None)
    monkeypatch.delitem(sys.modules, "agmodelselect.observability")
    with pytest.raises(ImportError, match=r"agmodelselect\[observability\]"):
        importlib.import_module("agmodelselect.observability")
