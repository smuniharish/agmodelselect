from importlib.metadata import version
from pathlib import Path

import pytest
from skills_ref import read_properties, validate

SKILLS = Path(__file__).resolve().parents[2] / "agmodelselect-skills" / "skills"


@pytest.mark.parametrize("name", ["agmodelselect", "agmodelselect-extend"])
def test_agent_skill_is_valid_and_targets_installed_api(name):
    skill = SKILLS / name
    assert validate(skill) == []
    assert read_properties(skill).metadata == {"version": version("agmodelselect")}
