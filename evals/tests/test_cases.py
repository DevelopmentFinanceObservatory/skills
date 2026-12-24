"""The case model's rules."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from skills_evals.cases import TriggerCase, load_cases, skill_names

SKILLS = skill_names(Path(__file__).parents[2])


def _case(**changes) -> dict:
    return {
        "id": "a",
        "invocation": "implicit",
        "skill": "imf-weo",
        "prompt": "p",
        "why": "w",
        **changes,
    }


@pytest.mark.parametrize(
    "changes",
    [
        {"skill": None},
        {"invocation": "negative"},
        {"also_allowed": ["imf-weo"]},
        {"prompt": "use imf-weo"},
        {"invocation": "explicit"},
        {"prompt": ""},
        {"unknown_field": 1},
        {"source": "langfuse"},
    ],
)
def test_a_malformed_case_is_refused(changes):
    with pytest.raises(ValidationError):
        TriggerCase.model_validate(_case(**changes))


def test_the_tags_name_the_source():
    assert TriggerCase.model_validate(_case()).tags == (
        "invocation:implicit",
        "source:handwritten",
        "skill:imf-weo",
    )
    assert "source:user" in TriggerCase.model_validate(_case(source="user")).tags


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("- {id: a, invocation: negative, prompt: p, why: w}\n" * 2, "repeated case ids"),
        (
            "- {id: a, invocation: negative, prompt: p, why: w}\n"
            "- {id: b, invocation: negative, prompt: p, why: w}\n",
            "repeat a prompt",
        ),
        (
            "- {id: a, invocation: implicit, skill: nope, prompt: p, why: w}\n",
            "unknown skills",
        ),
    ],
)
def test_a_bad_file_is_refused(tmp_path, text, message):
    path = tmp_path / "cases.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_cases(path, skills=SKILLS)


def test_a_directory_without_skills_is_refused(tmp_path):
    with pytest.raises(ValueError, match="no skills"):
        skill_names(tmp_path)
