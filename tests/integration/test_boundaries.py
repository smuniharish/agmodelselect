import asyncio
import subprocess
import sys

import agmodelselect
from examples import model_references, outcome_feedback, quickstart


def test_examples_return_original_references(capsys):
    quickstart.main()
    model_references.main()
    asyncio.run(outcome_feedback.main())
    assert capsys.readouterr().out.splitlines() == [
        "selected: reasoner",
        "rejected: fast ['missing_capability', 'metric_limit']",
        "langchain-like",
        "agno-like",
        "crewai-like",
        "custom",
        "drafter -> reviewer True",
    ]


def test_core_does_not_import_providers_inspect_models_or_contact_the_network():
    code = """
import asyncio
import importlib.metadata
from datetime import UTC, datetime
import socket
import sys
from importlib.abc import MetaPathFinder

blocked = {
    'langchain', 'langchain_core', 'agno', 'crewai', 'openai', 'anthropic', 'litellm',
    'agxai', 'learnweave', 'retrievalloom', 'resourcera',
}

class ForbidImports(MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname.split('.')[0] in blocked:
            raise AssertionError(f'Unexpected integration import: {fullname}')

def no_network(*args, **kwargs):
    raise AssertionError('Unexpected network request')

loop = asyncio.new_event_loop()  # its self-pipe is a local socket pair
sys.meta_path.insert(0, ForbidImports())
socket.create_connection = socket.getaddrinfo = no_network
socket.socket.connect = socket.socket.connect_ex = socket.socket.sendto = no_network

import agmodelselect as ag

class OpaqueModel:
    def __getattribute__(self, name):
        if name != '__class__':
            raise AssertionError(f'Unexpected model access: {name}')
        return super().__getattribute__(name)

runtime = ag.AGModelSelect()
profile = ag.LLMProfile(model_id='test', name='Test')
model = OpaqueModel()
runtime.register(ag.ModelRegistrationRequest(profile=profile, model=model))
assert runtime.discover(ag.ModelDiscoveryRequest()).matches[0].key == profile.key
assert runtime.evaluate(ag.ModelEvaluationRequest(key=profile.key)).eligible
result = runtime.select(ag.ModelSelectionRequest(task='chat'))
assert result.selected.model is model

async def feedback():
    await runtime.record_selection(ag.SelectionRecordRequest(result=result))
    await runtime.report_outcome(
        ag.OutcomeReportRequest(
            key=profile.key, task='chat', outcome='success', observed_at=datetime.now(UTC)
        )
    )
    return await runtime.load_history(ag.FeedbackHistoryRequest(task='chat'))

history = loop.run_until_complete(feedback())
loop.close()
assert len(history.observations) == 1
assert not (blocked & set(sys.modules))
dependencies = sorted(importlib.metadata.requires('agmodelselect'))
assert [item.split('>')[0].strip() for item in dependencies] == [
    'agxai', 'feedback-manager', 'pydantic'
], dependencies
assert dependencies[0].replace('"', "'").endswith("extra == 'observability'"), dependencies
"""
    result = subprocess.run(  # noqa: S603 -- fixed script and current interpreter
        [sys.executable, "-c", code], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


def test_runtime_only_exposes_selection_operations():
    from inspect import signature

    methods = {
        "register",
        "update",
        "unregister",
        "get",
        "list",
        "discover",
        "evaluate",
        "select",
        "record_evidence",
        "refresh",
        "record_selection",
        "report_outcome",
        "retract_outcome",
        "load_history",
    }
    runtime = agmodelselect.AGModelSelect()
    assert {name for name in dir(runtime) if not name.startswith("_")} == methods
    for method in methods:
        assert tuple(signature(getattr(runtime, method)).parameters) == ("request",)
