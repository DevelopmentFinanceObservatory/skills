"""Triggering cases: a prompt, the skill it must load and the skills it may load as well."""

from enum import StrEnum
from pathlib import Path
from typing import Annotated, Final, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

SKILL_FILE: Final = "SKILL.md"

NonEmptyStr = Annotated[str, Field(min_length=1)]


class Invocation(StrEnum):
    """How a prompt calls for a skill."""

    EXPLICIT = "explicit"
    IMPLICIT = "implicit"
    CONTEXTUAL = "contextual"
    NEGATIVE = "negative"


class Source(StrEnum):
    """Where a prompt came from."""

    HANDWRITTEN = "handwritten"
    USER = "user"


class TriggerCase(BaseModel):
    """One prompt and what it should load.

    Attributes:
        skill: The skill that must load, or None on a negative.
        also_allowed: Skills that may load beside it without failing the case.
        source: Whether we wrote the prompt or reworded a real user question.
        why: Why this is the right expectation.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]
    invocation: Invocation
    skill: str | None = None
    also_allowed: tuple[str, ...] = ()
    source: Source = Source.HANDWRITTEN
    prompt: NonEmptyStr
    why: NonEmptyStr

    @model_validator(mode="after")
    def _skill_matches_invocation(self) -> Self:
        """Reject a negative that names a skill, or any other case that names none."""
        if self.invocation is Invocation.NEGATIVE:
            if self.skill is not None or self.also_allowed:
                raise ValueError("a negative case names no skill")
            return self
        if self.skill is None:
            raise ValueError(f"a case with invocation {self.invocation.value!r} needs a skill")
        if self.skill in self.also_allowed:
            raise ValueError(f"{self.skill!r} is both required and also allowed")
        if (self.skill in self.prompt) != (self.invocation is Invocation.EXPLICIT):
            raise ValueError("an explicit prompt names its skill, and no other prompt may")
        return self

    @property
    def tags(self) -> tuple[str, ...]:
        """The groups the case is reported under."""
        tags = (f"invocation:{self.invocation.value}", f"source:{self.source.value}")
        return tags if self.skill is None else (*tags, f"skill:{self.skill}")


_CASES: Final = TypeAdapter(list[TriggerCase])


def skill_names(plugin_dir: Path) -> frozenset[str]:
    """Return the names of the skills a plugin directory offers.

    Raises:
        ValueError: The directory offers none.
    """
    names = frozenset(path.parent.name for path in plugin_dir.glob(f"skills/*/{SKILL_FILE}"))
    if not names:
        raise ValueError(f"no skills under {plugin_dir / 'skills'}")
    return names


def load_cases(path: Path, *, skills: frozenset[str]) -> list[TriggerCase]:
    """Load and check a case file.

    Args:
        path: A YAML list of cases.
        skills: The skills that exist.

    Raises:
        ValueError: A case is malformed, two share an id or prompt, or one names an unknown skill.
    """
    cases = _CASES.validate_python(yaml.safe_load(path.read_text(encoding="utf-8")))
    ids = [case.id for case in cases]
    if repeated := sorted({case_id for case_id in ids if ids.count(case_id) > 1}):
        raise ValueError(f"{path}: repeated case ids {repeated}")
    prompts = [case.prompt for case in cases]
    if copied := sorted({case.id for case in cases if prompts.count(case.prompt) > 1}):
        raise ValueError(f"{path}: cases {copied} repeat a prompt")
    for case in cases:
        named = {*case.also_allowed, *([case.skill] if case.skill else [])}
        if unknown := sorted(named - skills):
            raise ValueError(f"{path}: case {case.id!r} names unknown skills {unknown}")
    return cases
