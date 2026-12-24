"""Score a trial: the required skill loaded, and nothing outside the case's skills did."""

from dataclasses import dataclass
from typing import Final

from dfo_evals.checks import verdict
from dfo_evals.records import Verdict
from pydantic_evals.evaluators import EvaluationReason, Evaluator, EvaluatorContext

from skills_evals.cases import TriggerCase
from skills_evals.host import Trial

TRIGGERING: Final = "triggering"
LOADS_REQUIRED: Final = "loads_required"
LOADS_NOTHING_ELSE: Final = "loads_nothing_else"


def score(case: TriggerCase, trial: Trial) -> dict[str, EvaluationReason]:
    """Return each check's verdict on a trial.

    ``triggering`` decides the trial: it passes when neither other check fails.
    """
    if trial.error is not None:
        return {
            name: verdict(Verdict.UNVERIFIABLE, trial.error)
            for name in (LOADS_REQUIRED, LOADS_NOTHING_ELSE, TRIGGERING)
        }
    loaded = f"loaded {list(trial.loaded)}"
    missed = case.skill is not None and case.skill not in trial.loaded
    unexpected = [name for name in trial.loaded if name not in {case.skill, *case.also_allowed}]
    required = Verdict.FAIL if missed else Verdict.PASS
    return {
        LOADS_REQUIRED: verdict(Verdict.NOT_APPLICABLE if case.skill is None else required, loaded),
        LOADS_NOTHING_ELSE: verdict(
            Verdict.FAIL if unexpected else Verdict.PASS,
            f"unexpected {unexpected}" if unexpected else loaded,
        ),
        TRIGGERING: verdict(Verdict.FAIL if missed or unexpected else Verdict.PASS, loaded),
    }


@dataclass
class TriggerChecks(Evaluator[str, Trial, TriggerCase]):
    """Label every check's verdict on a trial."""

    def get_default_evaluation_name(self) -> str:
        """Name the evaluator after the check that decides a trial."""
        return TRIGGERING

    def evaluate(
        self, ctx: EvaluatorContext[str, Trial, TriggerCase]
    ) -> dict[str, EvaluationReason]:
        """Score the trial against the case in its metadata."""
        if ctx.metadata is None:
            raise ValueError(f"case {ctx.name!r} has no metadata")
        return score(ctx.metadata, ctx.output)
