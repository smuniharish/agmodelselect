import runpy
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def test_quickstart_selects_within_limits_and_executes(capsys: pytest.CaptureFixture[str]) -> None:
    runpy.run_path(str(EXAMPLES / "quickstart.py"), run_name="__main__")

    assert capsys.readouterr().out.splitlines() == [
        "selected: small",
        "rejected: large (metric_limit)",
        "rejected: mystery (unknown_metric)",
        "output: [small] Hello",
    ]


def test_local_models_execute_each_category(capsys: pytest.CaptureFixture[str]) -> None:
    runpy.run_path(str(EXAMPLES / "local_models.py"), run_name="__main__")

    lines = capsys.readouterr().out.splitlines()
    assert [line.split(":", 1)[0] for line in lines] == ["language", "embedding", "reranking"]


def test_persistent_registry_survives_a_restart(capsys: pytest.CaptureFixture[str]) -> None:
    runpy.run_path(str(EXAMPLES / "persistent_registry.py"), run_name="__main__")

    assert capsys.readouterr().out.splitlines() == [
        "after restart: attached=False",
        "after reattach: Hello, again",
    ]
