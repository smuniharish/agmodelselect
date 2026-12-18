"""The Agent Skills are valid, match the code exactly, and their scripts and templates pass."""

from __future__ import annotations

import enum
import importlib.util
import json
import re
import subprocess
import sys
import tomllib
from importlib import metadata
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from pydantic import BaseModel
from skills_ref import read_properties, validate

import agmodelselect
from agmodelselect import ModelRuntime

ROOT = Path(__file__).resolve().parents[2]
SKILLS_ROOT = ROOT / "agmodelselect-skills" / "skills"
SKILLS = sorted(path for path in SKILLS_ROOT.iterdir() if (path / "SKILL.md").is_file())
CORE = SKILLS_ROOT / "agmodelselect"
EXTEND = SKILLS_ROOT / "agmodelselect-extend"
API = CORE / "references" / "API.md"
LINK = re.compile(r"\]\(([^)#<>\s]+)(?:#[^)]*)?\)")
CODE = re.compile(r"`([^`]+)`")
by_name = pytest.mark.parametrize("skill", SKILLS, ids=lambda path: path.name)


def run(*arguments: str, cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - runs this repository's own files
        [sys.executable, "-W", "error", *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
        check=False,
        cwd=cwd,
    )


def pytest_run(target: Path, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    # A private basetemp keeps the nested run away from the user-wide pytest temp directory.
    return run(
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        f"--basetemp={tmp_path}",
        f"--rootdir={target}",
        str(target),
        cwd=target,
    )


def table(section: str) -> list[list[str]]:
    """Rows of the first Markdown table under ``## section`` in API.md, without the header."""
    text = API.read_text(encoding="utf-8").split(f"\n## {section}\n", 1)[1].split("\n## ", 1)[0]
    rows = [line for line in text.splitlines() if line.startswith("|")]
    return [[cell.strip() for cell in row.strip("|").split("|")] for row in rows[2:]]


def names(cell: str) -> set[str]:
    return set(CODE.findall(cell))


def test_both_skills_exist_and_skills_cli_discovers_them() -> None:
    assert [path.name for path in SKILLS] == ["agmodelselect", "agmodelselect-extend"]
    config = json.loads((ROOT / "skills.sh.json").read_text(encoding="utf-8"))
    assert [(ROOT / path).resolve() for path in config["paths"]] == [SKILLS_ROOT.resolve()]


@by_name
def test_the_skill_follows_the_agent_skills_specification(skill: Path) -> None:
    properties = read_properties(skill)

    assert validate(skill) == []
    assert properties.name == skill.name
    assert properties.license == "Apache-2.0"
    assert properties.metadata["version"] == metadata.version("agmodelselect")
    assert properties.description.startswith("Use this skill when")
    assert "Do not use it" in properties.description
    assert len((skill / "SKILL.md").read_text(encoding="utf-8").splitlines()) < 500


@by_name
def test_references_are_one_level_deep_linked_and_every_link_resolves(skill: Path) -> None:
    body = (skill / "SKILL.md").read_text(encoding="utf-8")
    references = sorted((skill / "references").iterdir())
    assert all(path.is_file() and path.suffix == ".md" for path in references)
    for path in references:
        assert f"](references/{path.name})" in body, f"SKILL.md never links {path.name}"
    for page in skill.rglob("*.md"):
        for target in LINK.findall(page.read_text(encoding="utf-8")):
            if "://" not in target:
                assert (page.parent / target).is_file(), f"{page.name} links to {target}"


@by_name
def test_every_bundled_script_and_asset_is_mentioned_by_the_skill(skill: Path) -> None:
    body = (skill / "SKILL.md").read_text(encoding="utf-8")
    bundled = [
        path
        for folder in ("scripts", "assets")
        if (skill / folder).is_dir()
        for path in (skill / folder).glob("*.py")
    ]
    assert bundled
    for path in bundled:
        assert f"{path.parent.name}/{path.name}" in body, f"SKILL.md never mentions {path.name}"


@by_name
def test_the_evals_are_well_formed(skill: Path) -> None:
    evals = json.loads((skill / "evals" / "evals.json").read_text(encoding="utf-8"))

    assert evals["skill_name"] == skill.name
    cases = evals["evals"]
    assert len(cases) >= 3
    assert len({case["id"] for case in cases}) == len(cases)
    for case in cases:
        assert case["prompt"].strip()
        assert case["expected_output"].strip()
        assert len(case["assertions"]) >= 3
        for file in case.get("files", []):
            assert (skill / "evals" / file).is_file(), file


@by_name
def test_the_trigger_queries_are_balanced_and_split(skill: Path) -> None:
    data = json.loads((skill / "evals" / "trigger_queries.json").read_text(encoding="utf-8"))
    queries = data["queries"]

    assert data["skill_name"] == skill.name
    assert len(queries) >= 16
    assert len({query["query"] for query in queries}) == len(queries)
    for split in ("train", "validation"):
        labels = [query["should_trigger"] for query in queries if query["split"] == split]
        assert True in labels, f"{split} has no query that should trigger"
        assert False in labels, f"{split} has no near-miss query"
    train = sum(query["split"] == "train" for query in queries)
    assert 0.5 <= train / len(queries) <= 0.7
    positives = sum(query["should_trigger"] for query in queries)
    assert 0.4 <= positives / len(queries) <= 0.6


def test_no_query_triggers_both_skills() -> None:
    def triggers(skill: Path) -> set[str]:
        data = json.loads((skill / "evals" / "trigger_queries.json").read_text(encoding="utf-8"))
        return {query["query"].lower() for query in data["queries"] if query["should_trigger"]}

    assert not triggers(CORE) & triggers(EXTEND), "a query must not trigger both skills"


def test_the_runtime_operations_match_the_code_exactly() -> None:
    documented = {}
    for operation, request, result in table("Runtime operations"):
        documented[CODE.findall(operation)[0]] = (CODE.findall(request)[0], CODE.findall(result)[0])
    public = {name for name in vars(ModelRuntime) if not name.startswith("_")}

    assert set(documented) == public
    for name, (request, result) in documented.items():
        hints = getattr(ModelRuntime, name).__annotations__
        assert hints["request"].__name__ == request, name
        returned = hints["return"]
        assert result in getattr(returned, "__name__", "") or result in str(returned), name


@pytest.mark.parametrize("section", ["Requests and results", "Shared contracts"])
def test_every_documented_contract_matches_its_fields_exactly(section: str) -> None:
    for contract, required, optional in table(section):
        model = getattr(agmodelselect, CODE.findall(contract)[0])
        assert issubclass(model, BaseModel)
        fields = model.model_fields
        actual_required = {name for name, field in fields.items() if field.is_required()}
        assert names(required) == actual_required, contract
        assert names(optional) == set(fields) - actual_required, contract


def test_every_documented_enumeration_matches_its_values_exactly() -> None:
    for enumeration, values in table("Enumerations"):
        kind = getattr(agmodelselect, CODE.findall(enumeration)[0])
        assert issubclass(kind, enum.Enum)
        assert CODE.findall(values) == [member.value for member in kind], enumeration


def test_a_stale_contract_table_would_fail() -> None:
    fields = set(agmodelselect.ExecutionOptions.model_fields)
    assert names("`timeout`, `max_attempts`, `idempotent`") != fields


def test_the_setup_check_passes() -> None:
    completed = run(str(CORE / "scripts" / "verify_setup.py"))

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "FAIL" not in completed.stdout
    assert completed.stdout.rstrip().endswith("All checks passed.")


def test_the_setup_check_reports_json() -> None:
    completed = run(str(CORE / "scripts" / "verify_setup.py"), "--json")
    report = json.loads(completed.stdout)

    assert completed.returncode == 0, completed.stderr
    assert report["ok"] is True
    assert report["summary"] == "All checks passed."
    assert {check["status"] for check in report["checks"]} <= {"PASS", "INFO"}


def test_the_setup_check_requires_the_package_dependency_ranges() -> None:
    spec = importlib.util.spec_from_file_location(
        "verify_setup", CORE / "scripts" / "verify_setup.py"
    )
    assert spec is not None
    assert spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    declared = {}
    for text in project["dependencies"]:
        requirement = Requirement(text)
        if requirement.marker is None or requirement.marker.evaluate():
            bounds = {spec.operator: spec.version for spec in requirement.specifier}
            declared[requirement.name] = (
                tuple(int(part) for part in bounds[">="].split(".")),
                tuple(int(part) for part in bounds["<"].split(".")),
            )

    assert declared == script.REQUIRED


def test_the_selection_policy_template_passes(tmp_path: Path) -> None:
    completed = pytest_run(CORE / "assets", tmp_path)

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "7 passed" in completed.stdout


def test_the_extension_templates_pass_their_tests(tmp_path: Path) -> None:
    completed = pytest_run(EXTEND / "assets", tmp_path)

    assert completed.returncode == 0, completed.stdout + completed.stderr
    # 10 store-contract promises and 7 adapter checks.
    assert "17 passed" in completed.stdout


def test_the_store_check_passes_a_conforming_store() -> None:
    completed = run(
        str(EXTEND / "scripts" / "check_store.py"),
        "store_template:create_store",
        "--path",
        str(EXTEND / "assets"),
        "--json",
    )
    report = json.loads(completed.stdout)

    assert completed.returncode == 0, completed.stderr
    assert report["ok"] is True
    assert len(report["promises"]) == 10


def test_the_store_check_names_a_broken_promise(tmp_path: Path) -> None:
    (tmp_path / "volatile.py").write_text(
        "from agmodelselect import InMemoryMetadataStore\n\n\n"
        "def create(location):\n"
        "    return InMemoryMetadataStore()\n",
        encoding="utf-8",
    )
    completed = run(
        str(EXTEND / "scripts" / "check_store.py"), "volatile:create", "--path", str(tmp_path)
    )

    assert completed.returncode == 1
    assert "FAIL  restart_keeps_metadata_but_not_runtime_objects" in completed.stdout
    assert completed.stdout.rstrip().endswith("1 of 10 store promises failed.")


def test_the_store_check_rejects_an_unloadable_factory() -> None:
    completed = run(str(EXTEND / "scripts" / "check_store.py"), "no_such_module:create")

    assert completed.returncode == 2
    assert "could not load no_such_module:create" in completed.stdout
