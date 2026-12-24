"""Run the triggering cases, write a run record and print the rates.

Exit codes follow the search evals: 0 when every trial passed, 1 when one failed, 2 on a
setup error or crash, and 3 when nothing failed but a session was lost to infrastructure.

One short session runs first, so a missing login, an unknown model or a plugin that does not
load stops the run before the cases spend anything. Each trial is saved as it finishes.
"""

import argparse
import asyncio
import fnmatch
import json
import math
import signal
import subprocess
import sys
import traceback
from collections.abc import Awaitable, Callable, Coroutine, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from dfo_evals.records import FaultClass, Run, RunManifest, Verdict, write_run
from dfo_evals.report import AnyReportCase, AnyReportCaseFailure, input_digest, run_from_report
from dfo_evals.summary import GroupSummary, display_percent, summarise_run
from pydantic_evals import Case, Dataset
from pydantic_evals.reporting import EvaluationReport

from skills_evals.cases import TriggerCase, load_cases, skill_names
from skills_evals.checks import TRIGGERING, TriggerChecks
from skills_evals.host import Trial, run_prompt

SUITE: Final = "skills-triggering"
# The results page compares each run with the one before it in its suite, so a run of some
# cases goes under a suite of its own.
SELECTION_SUITE: Final = f"{SUITE}-selection"
# Holds one file of trials per run. It has no manifests, so record readers find no run in it.
OUTPUTS_DIR: Final = "outputs"
PREFLIGHT_PROMPT: Final = "Reply with the word ready."
DEFAULT_MODEL: Final = "claude-sonnet-5-6"
# Claude Code's own default for this model.
DEFAULT_EFFORT: Final = "medium"
EFFORTS: Final = ("low", "medium", "high", "xhigh", "max")
DEFAULT_TRIALS: Final = 3
DEFAULT_CONCURRENCY: Final = 4
DEFAULT_TIMEOUT_S: Final = 180.0
_PROJECT: Final = Path(__file__).resolve().parents[2]

EXIT_CLEAN: Final = 0
EXIT_FINDINGS: Final = 1
EXIT_CRASH: Final = 2
EXIT_INFRA: Final = 3


class CostLimitError(Exception):
    """The run reached its cost limit before every trial had started."""


type Report = EvaluationReport[str, Trial, TriggerCase]


def _positive_int(value: str) -> int:
    """Parse an argument that must be a whole number of at least 1."""
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError(f"{value} is less than 1")
    return number


def _positive_seconds(value: str) -> float:
    """Parse an argument that must be a finite number of seconds above 0."""
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError(f"{value} is not a positive number of seconds")
    return seconds


def _positive_usd(value: str) -> float:
    """Parse an argument that must be a finite amount above 0."""
    amount = float(value)
    if not math.isfinite(amount) or amount <= 0:
        raise argparse.ArgumentTypeError(f"{value} is not a positive amount")
    return amount


def parser() -> argparse.ArgumentParser:
    """Return the command's argument parser."""
    result = argparse.ArgumentParser(description="Test which skills load for each prompt.")
    result.add_argument("--model", default=DEFAULT_MODEL)
    result.add_argument("--effort", choices=EFFORTS, default=DEFAULT_EFFORT)
    result.add_argument("--trials", type=_positive_int, default=DEFAULT_TRIALS)
    result.add_argument("--case", default="*", help="run only case ids matching this glob")
    result.add_argument("--concurrency", type=_positive_int, default=DEFAULT_CONCURRENCY)
    result.add_argument(
        "--timeout", type=_positive_seconds, default=DEFAULT_TIMEOUT_S, help="per session, s"
    )
    result.add_argument(
        "--max-cost", type=_positive_usd, help="start no session once the run has cost this, USD"
    )
    result.add_argument("--plugin-dir", type=Path, default=_PROJECT.parent)
    result.add_argument("--cases", type=Path, default=_PROJECT / "cases" / "triggering.yaml")
    result.add_argument("--records", type=Path, default=_PROJECT / "runs")
    return result


def plugin_revision(plugin_dir: Path) -> str:
    """Return the commit the skills are at, with ``-dirty`` when they have local changes."""

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(plugin_dir), *args], check=True, capture_output=True, text=True
        ).stdout.strip()

    dirty = git("status", "--porcelain", "--", "skills", ".claude-plugin")
    return git("rev-parse", "HEAD") + ("-dirty" if dirty else "")


def triggering_dataset(cases: Sequence[TriggerCase]) -> Dataset[str, Trial, TriggerCase]:
    """Return the cases as a dataset whose inputs are the prompts."""
    return Dataset[str, Trial, TriggerCase](
        name=SUITE,
        cases=[
            Case[str, Trial, TriggerCase](name=case.id, inputs=case.prompt, metadata=case)
            for case in cases
        ],
        evaluators=[TriggerChecks()],
    )


def _tags(case: AnyReportCase | AnyReportCaseFailure) -> tuple[str, ...]:
    """Return the tags of the case a report entry ran."""
    if not isinstance(case.metadata, TriggerCase):
        raise TypeError(f"case {case.name!r} has no metadata")
    return case.metadata.tags


def _fault(case: AnyReportCase | AnyReportCaseFailure) -> FaultClass | None:
    """Return an infra fault for a session that measured the environment."""
    output = getattr(case, "output", None)
    return FaultClass.INFRA if isinstance(output, Trial) and output.error is not None else None


def raise_on_crash(report: Report) -> None:
    """Raise when a task or evaluator raised, since that is a fault in this code.

    A trial the cost limit skipped is not a crash.
    """
    messages = [
        f"{failure.name}: {failure.error_message}"
        for failure in report.failures
        if not failure.error_message.startswith(CostLimitError.__name__)
    ]
    messages += [
        f"{case.name}: {failure.error_message}"
        for case in report.cases
        for failure in case.evaluator_failures
    ]
    if messages:
        raise RuntimeError(f"{len(messages)} trial(s) crashed: {messages}")


def environment(
    sessions: Sequence[Trial], *, model: str, effort: str, repeat: int
) -> dict[str, str]:
    """Return the settings and totals the manifest records.

    Args:
        sessions: Every session of the run, the first short one included.
        model: Claude model id.
        effort: Claude Code effort level.
        repeat: Trials per case.
    """
    versions = sorted({session.cli_version for session in sessions if session.cli_version})
    return {
        "host": "claude-code",
        "cli_version": "+".join(versions) or "unknown",
        "model": model,
        "effort": effort,
        "sampling": f"trials={repeat}",
        "listing_truncated": str(any(session.listing_truncated for session in sessions)).lower(),
        "cost_usd": f"{sum(session.cost_usd or 0.0 for session in sessions):.4f}",
        # The total leaves these out, so it is a lower bound when there are any.
        "sessions_without_cost": str(sum(session.cost_usd is None for session in sessions)),
    }


def cases_digest(cases: Sequence[TriggerCase]) -> str:
    """Return a digest of what the cases test, whatever their order, ``why`` and ``source``.

    The results page compares two runs only when their digests match.
    """
    ordered = sorted(cases, key=lambda case: case.id)
    return input_digest(
        [case.model_dump(mode="json", exclude={"why", "source"}) for case in ordered]
    )


def exit_code(run: Run) -> int:
    """Return 1 when a trial failed, else 3 when one was lost, else 0."""
    summary = summarise_run(run=run).all_cases
    if summary.passes < summary.scored_trials:
        return EXIT_FINDINGS
    return EXIT_INFRA if summary.excluded_trials else EXIT_CLEAN


def _rate_line(name: str, group: GroupSummary) -> str:
    """Return one group's pass rate as a line of the printed table."""
    rate = display_percent(group.success_rate)
    shown = "n/a" if rate is None else f"{rate:.1f}%"
    lost = f", {group.excluded_trials} lost" if group.excluded_trials else ""
    return f"  {name:<36}{shown:>7}  ({group.passes}/{group.scored_trials} trials{lost})"


def render(run: Run) -> str:
    """Return the rates by group, then each trial that did not pass."""
    summary = summarise_run(run=run)
    lines = [_rate_line("all", summary.all_cases)]
    lines += [_rate_line(tag, group) for tag, group in summary.by_tag.items()]
    for result in run.results:
        headline = next(check for check in result.checks if check.name == TRIGGERING)
        if headline.verdict is not Verdict.PASS:
            outcome = "lost" if result.fault else "fail"
            lines.append(f"{outcome} {result.case_id} [{result.trial}]: {headline.detail}")
    settings = " ".join(f"{key}={value}" for key, value in run.manifest.environment.items())
    return "\n".join([*lines, settings])


async def preflight(ask: Callable[[str], Awaitable[Trial]]) -> Trial:
    """Run one short session and return it.

    Raises:
        RuntimeError: The session failed, so every case would.
    """
    trial = await ask(PREFLIGHT_PROMPT)
    if trial.error is not None:
        raise RuntimeError(f"the first session failed, so no case ran: {trial.error}")
    return trial


async def execute(args: argparse.Namespace) -> int:
    """Run the selected cases, write the record and return the exit code."""
    plugin_dir = args.plugin_dir.resolve()
    skills = skill_names(plugin_dir)
    every_case = load_cases(args.cases, skills=skills)
    cases = [case for case in every_case if fnmatch.fnmatch(case.id, args.case)]
    if not cases:
        raise ValueError(f"no case id matches {args.case!r}")
    case_ids = {case.prompt: case.id for case in cases}
    suite = SUITE if len(cases) == len(every_case) else SELECTION_SUITE
    revision = plugin_revision(plugin_dir)
    started_at = datetime.now(UTC)
    run_id = started_at.strftime("%Y%m%dT%H%M%SZ")
    outputs = args.records / OUTPUTS_DIR / f"{run_id}.jsonl"
    outputs.parent.mkdir(parents=True, exist_ok=True)

    async def ask(prompt: str) -> Trial:
        """Run one session with the run's settings."""
        return await run_prompt(
            prompt,
            plugin_dir=plugin_dir,
            model=args.model,
            effort=args.effort,
            expected=skills,
            timeout_s=args.timeout,
        )

    settings = {"model": args.model, "effort": args.effort, "revision": revision}
    # Mode "x" refuses a second run started in the same second, before it spends anything.
    with outputs.open("x", encoding="utf-8") as handle:
        first = await preflight(ask)
        spent = first.cost_usd or 0.0
        skipped = 0

        async def task(prompt: str) -> Trial:
            """Run one trial and save it, unless the run has reached its cost limit."""
            nonlocal spent, skipped
            if args.max_cost is not None and spent >= args.max_cost:
                skipped += 1
                raise CostLimitError
            trial = await ask(prompt)
            spent += trial.cost_usd or 0.0
            line = {"case_id": case_ids[prompt], **settings, **asdict(trial)}
            handle.write(json.dumps(line) + "\n")
            handle.flush()
            return trial

        print(f"trials: {outputs}", flush=True)
        report = await triggering_dataset(cases).evaluate(
            task,
            name=suite,
            max_concurrency=args.concurrency,
            repeat=args.trials,
            progress=sys.stderr.isatty(),
        )
    raise_on_crash(report)
    if skipped:
        raise CostLimitError(
            f"stopped at ${spent:.2f}, the limit being ${args.max_cost:.2f}, with {skipped} "
            f"trial(s) not run; the finished ones are in {outputs}"
        )
    run = run_from_report(
        report=report,
        manifest=RunManifest(
            suite=suite,
            run_id=run_id,
            started_at=started_at,
            finished_at=datetime.now(UTC),
            revision=revision,
            environment=environment(
                [first, *(case.output for case in report.cases)],
                model=args.model,
                effort=args.effort,
                repeat=args.trials,
            ),
            dataset_digest=cases_digest(cases),
            headline_check=TRIGGERING,
        ),
        tags_of=_tags,
        fault_of=_fault,
    )
    # Before printing, which fails when the reader has gone.
    record = write_run(root=args.records, run=run)
    print(render(run))
    print(f"record: {record}")
    if untested := sorted(skills - {case.skill for case in every_case}):
        print(f"skills without a case: {', '.join(untested)}")
    return exit_code(run)


async def _stoppable(work: Coroutine[Any, Any, int]) -> int:
    """Await work, cancelling it on a stop signal so that its sessions are killed."""
    task = asyncio.ensure_future(work)
    loop = asyncio.get_running_loop()
    for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT):
        # nohup starts a process with SIGHUP ignored, so that it outlives the terminal.
        if signal.getsignal(number) is not signal.SIG_IGN:
            loop.add_signal_handler(number, task.cancel)
    return await task


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command. A setup error or crash prints its traceback and returns 2, never 1."""
    args = parser().parse_args(argv)
    try:
        return asyncio.run(_stoppable(execute(args)))
    except (asyncio.CancelledError, KeyboardInterrupt):
        print("stopped by a signal; finished trials are saved", file=sys.stderr)
        return EXIT_CRASH
    except CostLimitError as error:
        print(error, file=sys.stderr)
        return EXIT_CRASH
    except Exception:
        traceback.print_exc()
        return EXIT_CRASH


if __name__ == "__main__":
    sys.exit(main())
