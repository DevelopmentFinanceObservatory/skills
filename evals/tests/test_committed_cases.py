"""The committed case file against the skills on disk."""

from pathlib import Path

from skills_evals.cases import Invocation, load_cases, skill_names

EVALS = Path(__file__).parents[1]


def test_the_committed_cases_cover_every_skill_and_invocation():
    skills = skill_names(EVALS.parent)
    cases = load_cases(EVALS / "cases" / "triggering.yaml", skills=skills)
    # README.md, "Add a case", says how to write one for a new skill.
    assert skills - {case.skill for case in cases} == set()
    assert {case.invocation for case in cases} == set(Invocation)
