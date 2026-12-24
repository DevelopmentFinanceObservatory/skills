"""Scoring, exit codes and the record, with sessions replaced by fixed trials."""

import asyncio
import json
import os
import shutil
import signal
import subprocess
from dataclasses import replace

import pytest
from dfo_evals.records import FaultClass, read_run

from skills_evals import run as run_module
from skills_evals.cases import TriggerCase
from skills_evals.checks import score
from skills_evals.host import Trial

SKILLS = ("imf-weo",)
POSITIVE = TriggerCase(
    id="p",
    invocation="implicit",
    skill="imf-weo",
    also_allowed=("oda-crs",),
    prompt="weo",
    why="w",
)
NEGATIVE = TriggerCase(id="n", invocation="negative", prompt="hello", why="w")


@pytest.mark.parametrize(
    ("case", "loaded", "required", "nothing_else", "triggering"),
    [
        (POSITIVE, ("imf-weo",), "pass", "pass", "pass"),
        (POSITIVE, ("oda-crs", "imf-weo"), "pass", "pass", "pass"),
        (POSITIVE, (), "fail", "pass", "fail"),
        (POSITIVE, ("oda-crs",), "fail", "pass", "fail"),
        (POSITIVE, ("imf-weo", "oda-dac1"), "pass", "fail", "fail"),
        (NEGATIVE, (), "n/a", "pass", "pass"),
        (NEGATIVE, ("imf-weo",), "n/a", "fail", "fail"),
    ],
)
def test_score(case, loaded, required, nothing_else, triggering):
    verdicts = {name: reason.value for name, reason in score(case, Trial(loaded=loaded)).items()}
    assert verdicts == {
        "loads_required": required,
        "loads_nothing_else": nothing_else,
        "triggering": triggering,
    }


CASES = """
- {id: weo, invocation: implicit, skill: imf-weo, prompt: weo, why: w}
- {id: none, invocation: negative, prompt: hello, why: w}
"""


def _paths(tmp_path) -> list[str]:
    """Write a case file and a plugin with one skill, and return the arguments that use them."""
    cases = tmp_path / "cases.yaml"
    cases.write_text(CASES, encoding="utf-8")
    for name in SKILLS:
        skill = tmp_path / "plugin" / "skills" / name / "SKILL.md"
        skill.parent.mkdir(parents=True, exist_ok=True)
        skill.write_text("a skill", encoding="utf-8")
    plugin = ["--plugin-dir", str(tmp_path / "plugin")]
    return ["--cases", str(cases), "--records", str(tmp_path / "runs"), *plugin]


def _main(monkeypatch, tmp_path, trials: dict[str, Trial], *args: str) -> int:
    async def fake(prompt, **_):
        return QUIET if prompt == run_module.PREFLIGHT_PROMPT else trials[prompt]

    monkeypatch.setattr(run_module, "run_prompt", fake)
    monkeypatch.setattr(run_module, "plugin_revision", lambda _: "abc")
    return run_module.main([*_paths(tmp_path), "--trials", "2", *args])


HIT = Trial(loaded=("imf-weo",), listed=SKILLS, cost_usd=0.5, cli_version="1")
QUIET = Trial(listed=SKILLS, cost_usd=0.25, cli_version="1")
LOST = Trial(error="rate limited")


@pytest.mark.parametrize(
    ("trials", "code"),
    [
        ({"weo": HIT, "hello": QUIET}, 0),
        ({"weo": QUIET, "hello": QUIET}, 1),
        ({"weo": HIT, "hello": LOST}, 3),
        ({"weo": QUIET, "hello": LOST}, 1),
        ({"weo": HIT}, 2),
    ],
)
def test_exit_code(monkeypatch, tmp_path, trials, code):
    assert _main(monkeypatch, tmp_path, trials) == code


def test_the_record_reads_back(monkeypatch, tmp_path, capsys):
    _main(monkeypatch, tmp_path, {"weo": HIT, "hello": LOST})
    (directory,) = (tmp_path / "runs" / "skills-triggering").iterdir()
    run = read_run(directory)
    assert [(result.case_id, result.trial) for result in run.results] == [
        ("none", 1),
        ("none", 2),
        ("weo", 1),
        ("weo", 2),
    ]
    assert {result.fault for result in run.results} == {None, FaultClass.INFRA}
    # Two cases that loaded and the first session, with two lost sessions of unknown cost.
    assert run.manifest.environment["cost_usd"] == "1.2500"
    assert run.manifest.environment["sessions_without_cost"] == "2"
    assert _saved_case_ids(tmp_path) == ["none", "none", "weo", "weo"]
    assert "lost none [1]: rate limited" in capsys.readouterr().out


def _saved_case_ids(tmp_path) -> list[str]:
    (outputs,) = (tmp_path / "runs" / "outputs").iterdir()
    lines = outputs.read_text(encoding="utf-8").splitlines()
    return sorted(json.loads(line)["case_id"] for line in lines)


def test_a_selection_goes_under_its_own_suite(monkeypatch, tmp_path):
    assert _main(monkeypatch, tmp_path, {"weo": HIT}, "--case", "we*") == 0
    suites = {path.name for path in (tmp_path / "runs").iterdir()}
    assert suites == {"outputs", "skills-triggering-selection"}


def test_a_crash_keeps_the_finished_trials(monkeypatch, tmp_path):
    assert _main(monkeypatch, tmp_path, {"weo": HIT}) == 2
    assert _saved_case_ids(tmp_path) == ["weo", "weo"]


def test_the_cost_limit_stops_new_sessions(monkeypatch, tmp_path, capsys):
    # The first session costs 0.25 and each trial of this case 0.5, so the second is not run.
    args = ("--case", "weo", "--concurrency", "1", "--max-cost", "0.75")
    assert _main(monkeypatch, tmp_path, {"weo": HIT}, *args) == 2
    assert _saved_case_ids(tmp_path) == ["weo"]
    assert {path.name for path in (tmp_path / "runs").iterdir()} == {"outputs"}
    error = capsys.readouterr().err
    assert "stopped at $0.75" in error
    assert "1 trial(s) not run" in error


def test_a_limit_the_run_reaches_on_its_last_trial_keeps_the_record(monkeypatch, tmp_path):
    args = ("--case", "weo", "--concurrency", "1", "--max-cost", "1.25")
    assert _main(monkeypatch, tmp_path, {"weo": HIT}, *args) == 0


def test_a_crash_is_reported_when_the_cost_limit_is_reached_too(monkeypatch, tmp_path, capsys):
    # "weo" has no trial, so both of its trials raise KeyError before "hello" reaches the limit.
    args = ("--concurrency", "1", "--max-cost", "0.5")
    assert _main(monkeypatch, tmp_path, {"hello": QUIET}, *args) == 2
    error = capsys.readouterr().err
    assert "2 trial(s) crashed" in error
    assert "KeyError" in error


def test_skills_without_a_case_are_listed(monkeypatch, tmp_path, capsys):
    _paths(tmp_path)
    extra = tmp_path / "plugin" / "skills" / "oda-crs" / "SKILL.md"
    extra.parent.mkdir(parents=True)
    extra.write_text("a skill", encoding="utf-8")
    # The whole file counts, so a selection does not list the skills it left out.
    _main(monkeypatch, tmp_path, {"hello": QUIET}, "--case", "none")
    assert "skills without a case: oda-crs\n" in capsys.readouterr().out


def test_a_failed_first_session_stops_the_run(monkeypatch, tmp_path):
    monkeypatch.setattr(run_module, "PREFLIGHT_PROMPT", "check")
    prompts = []

    async def lost(prompt, **_):
        prompts.append(prompt)
        return LOST

    monkeypatch.setattr(run_module, "run_prompt", lost)
    monkeypatch.setattr(run_module, "plugin_revision", lambda _: "abc")
    assert run_module.main(_paths(tmp_path)) == 2
    assert prompts == ["check"]


def test_unwritable_records_stop_the_run_before_any_session(monkeypatch, tmp_path):
    (tmp_path / "runs").write_text("a file", encoding="utf-8")
    monkeypatch.setattr(run_module, "preflight", None)
    assert _main(monkeypatch, tmp_path, {}) == 2


@pytest.mark.parametrize("option", ["--timeout", "--max-cost"])
@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf"])
def test_a_timeout_and_a_cost_limit_must_be_positive(option, value):
    with pytest.raises(SystemExit) as stopped:
        run_module.parser().parse_args([option, value])
    assert stopped.value.code == 2


def test_the_settings_reach_every_session(monkeypatch, tmp_path):
    seen = []

    async def fake(prompt, **settings):
        seen.append(tuple(settings[name] for name in ("model", "effort", "timeout_s", "expected")))
        # Each finished trial is on disk before the next session starts.
        saved.append(len(_saved_case_ids(tmp_path)))
        return replace(HIT, listing_truncated=True) if prompt == "weo" else QUIET

    saved: list[int] = []
    _main(monkeypatch, tmp_path, {"weo": HIT, "hello": QUIET})
    shutil.rmtree(tmp_path / "runs")
    monkeypatch.setattr(run_module, "run_prompt", fake)
    args = [
        "--model",
        "other",
        "--effort",
        "low",
        "--timeout",
        "7",
        "--concurrency",
        "1",
        "--trials",
        "2",
    ]
    paths = _paths(tmp_path)
    assert run_module.main([*args, *paths]) == 0
    assert set(seen) == {("other", "low", 7.0, frozenset(SKILLS))}
    assert saved == [0, 0, 1, 2, 3]
    (directory,) = (tmp_path / "runs" / "skills-triggering").iterdir()
    settings = read_run(directory).manifest.environment
    assert (settings["model"], settings["effort"]) == ("other", "low")
    assert settings["listing_truncated"] == "true"
    (outputs,) = (tmp_path / "runs" / "outputs").iterdir()
    line = json.loads(outputs.read_text(encoding="utf-8").splitlines()[0])
    assert (line["model"], line["effort"], line["revision"]) == ("other", "low", "abc")


def test_a_reader_that_has_gone_does_not_cost_the_record(monkeypatch, tmp_path):
    def broken(_):
        raise BrokenPipeError

    monkeypatch.setattr(run_module, "render", broken)
    assert _main(monkeypatch, tmp_path, {"weo": HIT, "hello": QUIET}) == 2
    (directory,) = (tmp_path / "runs" / "skills-triggering").iterdir()
    assert read_run(directory).results


def test_the_digest_covers_what_a_case_tests_and_no_more():
    digest = run_module.cases_digest([POSITIVE, NEGATIVE])
    reworded = POSITIVE.model_copy(update={"why": "other", "source": "user"})
    assert run_module.cases_digest([NEGATIVE, reworded]) == digest
    stricter = POSITIVE.model_copy(update={"also_allowed": ()})
    assert run_module.cases_digest([stricter, NEGATIVE]) != digest


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT])
def test_a_stop_signal_cancels_the_sessions(monkeypatch, tmp_path, number):
    cancelled = []

    async def slow(prompt, **_):
        if prompt == run_module.PREFLIGHT_PROMPT:
            return QUIET
        os.kill(os.getpid(), number)
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.append(prompt)
            raise

    _main(monkeypatch, tmp_path, {"weo": HIT, "hello": QUIET})
    shutil.rmtree(tmp_path / "runs")
    monkeypatch.setattr(run_module, "run_prompt", slow)
    paths = _paths(tmp_path)
    # Background jobs and nohup start with a signal ignored, which would hide it here.
    default = signal.default_int_handler if number == signal.SIGINT else signal.SIG_DFL
    before = signal.signal(number, default)
    try:
        assert run_module.main(paths) == 2
    finally:
        signal.signal(number, before)
    assert cancelled


def test_a_run_under_nohup_survives_the_terminal(monkeypatch, tmp_path):
    async def hang_up(prompt, **_):
        os.kill(os.getpid(), signal.SIGHUP)
        return QUIET

    _main(monkeypatch, tmp_path, {"weo": HIT, "hello": QUIET})
    shutil.rmtree(tmp_path / "runs")
    monkeypatch.setattr(run_module, "run_prompt", hang_up)
    paths = _paths(tmp_path)
    before = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        assert run_module.main([*paths, "--case", "none"]) == 0
    finally:
        signal.signal(signal.SIGHUP, before)


def test_a_glob_matching_nothing_is_a_setup_error(monkeypatch, tmp_path):
    assert _main(monkeypatch, tmp_path, {}, "--case", "zzz") == 2


def test_the_revision_marks_changed_skills(tmp_path):
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)

    git("init")
    skill = tmp_path / "skills" / "a" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("one", encoding="utf-8")
    git("add", ".")
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-m", "x")
    clean = run_module.plugin_revision(tmp_path)
    (tmp_path / "notes.md").write_text("elsewhere", encoding="utf-8")
    assert run_module.plugin_revision(tmp_path) == clean
    skill.write_text("two", encoding="utf-8")
    assert run_module.plugin_revision(tmp_path) == f"{clean}-dirty"
