import subprocess
import sys

import agmodelselect
from examples import model_references, quickstart


def test_examples_return_original_references(capsys):
    quickstart.main()
    model_references.main()
    assert capsys.readouterr().out.splitlines() == [
        "reasoner",
        "langchain-like",
        "agno-like",
        "crewai-like",
        "custom",
    ]


def test_core_does_not_import_providers_inspect_models_or_contact_the_network():
    code = """
import importlib.metadata
import socket
import sys
from importlib.abc import MetaPathFinder

blocked = {
    'langchain', 'langchain_core', 'agno', 'crewai', 'openai', 'anthropic',
    'agxai', 'feedback_manager', 'resourcera', 'sufficiency_engine', 'psycopg', 'redis',
}

class ForbidImports(MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname.split('.')[0] in blocked:
            raise AssertionError(f'Unexpected integration import: {fullname}')

def no_network(*args, **kwargs):
    raise AssertionError('Unexpected network request')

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
assert runtime.select(ag.ModelSelectionRequest()).selected.model is model
assert not (blocked & set(sys.modules))
dependencies = importlib.metadata.requires('agmodelselect')
assert len(dependencies) == 1 and dependencies[0].startswith('pydantic')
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
    }
    runtime = agmodelselect.AGModelSelect()
    assert {name for name in dir(runtime) if not name.startswith("_")} == methods
    for method in methods:
        assert tuple(signature(getattr(runtime, method)).parameters) == ("request",)
