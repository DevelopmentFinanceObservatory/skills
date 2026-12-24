"""The committed case file against the skills on disk."""

from pathlib import Path

from skills_evals.cases import Invocation, load_cases, skill_names

EVALS = Path(__file__).parents[1]


def test_the_committed_cases_load_and_cover_every_invocation():
    skills = skill_names(EVALS.parent)
    cases = load_cases(EVALS / "cases" / "triggering.yaml", skills=skills)
    assert {case.invocation for case in cases} == set(Invocation)
