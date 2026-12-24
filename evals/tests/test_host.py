"""Session parsing over recorded streams, and the subprocess's failure paths."""

import asyncio
import json
import os
import stat
import sys
import time
from pathlib import Path

import pytest

from skills_evals import host
from skills_evals.host import Trial, check_setup, command, parse_stream, session_env

FIXTURES = Path(__file__).parent / "fixtures"
SKILLS_ON_DISK = frozenset(
    path.parent.name for path in Path(__file__).parents[2].glob("skills/*/SKILL.md")
)


def _lines(name: str) -> list[str]:
    return (FIXTURES / f"{name}.jsonl").read_text(encoding="utf-8").split("\n")


def test_recorded_loads_are_read_in_order_without_the_prefix():
    trial = parse_stream(_lines("three_skills"))
    assert trial.loaded == ("debt-sustainability", "debt-concepts", "debt-ids")
    assert trial.error is None
    assert trial.text
    assert trial.cost_usd > 0


def test_recorded_session_without_a_load():
    trial = parse_stream(_lines("no_skill"))
    assert trial.loaded == ()
    assert trial.error is None
    assert "imf-weo" in trial.listed
    assert "doctor" not in trial.listed


def test_a_bare_name_loads_the_plugin_skill():
    assert parse_stream(_lines("bare_name")).loaded == ("imf-weo",)


def test_a_refused_call_is_not_a_load():
    trial = parse_stream(_lines("refused_skill"))
    assert trial.loaded == ()
    assert trial.refused == ("no-such-skill",)
    assert trial.error is None


def test_a_bad_model_is_an_error_with_the_cli_message():
    assert parse_stream(_lines("bad_model")).error.startswith("There's an issue with the selected")


def test_a_line_that_is_not_json_is_an_error():
    lines = _lines("no_skill")
    lines.insert(1, '{"type": "assis')
    assert "not JSON" in parse_stream(lines).error


def _with_skill_call(arguments: dict, *results: dict) -> Trial:
    """Read the recorded session without a load, with one Skill call and its results added."""
    call = {"type": "tool_use", "id": "1", "name": "Skill", "input": arguments}
    blocks = [{"type": "tool_result", "tool_use_id": "1", **result} for result in results]
    events = [
        {"type": "assistant", "message": {"content": [call]}},
        {"type": "user", "message": {"content": blocks}},
    ]
    init, *rest = _lines("no_skill")
    return parse_stream([init, *map(json.dumps, events), *rest])


def test_a_skill_call_that_cannot_be_read_loses_the_session():
    assert _with_skill_call({"skill": "dfo:imf-weo"}, {}).loaded == ("imf-weo",)
    assert _with_skill_call({"skill": "dfo:imf-weo"}).error == "a Skill call has no result"
    assert _with_skill_call({}, {}).error == "a Skill call that succeeded names no skill"
    assert _with_skill_call({}, {"is_error": True}).error is None


@pytest.mark.parametrize(
    "line",
    [
        "null",
        "3",
        "[]",
        '{"type": "system", "subtype": "init"}',
        '{"type": "result"}',
        '{"type": "assistant"}',
        '{"type": "assistant", "message": {"content": null}}',
    ],
)
def test_an_event_in_another_form_loses_the_session(line):
    lines = [*_lines("no_skill"), line]
    assert parse_stream(lines).error.startswith("unexpected event in the output")


def test_a_session_that_never_started_is_an_error():
    assert parse_stream([""]).error == "the session did not start"


def test_a_session_without_a_result_is_an_error():
    lines = [line for line in _lines("no_skill") if '"type": "result"' not in line]
    assert parse_stream(lines).error == "the session ended without a result"


@pytest.mark.parametrize(
    "change",
    [{"is_error": True}, {"subtype": "error_during_execution"}],
)
def test_a_failed_result_is_an_error(change):
    *events, result = [json.loads(line) for line in _lines("no_skill") if line]
    lines = [json.dumps(event) for event in [*events, {**result, **change}]]
    assert parse_stream(lines).error is not None


def test_a_listing_that_differs_from_disk_is_an_error():
    trial = Trial(listed=("imf-weo",), tools=("Skill",))
    assert check_setup(trial, expected=frozenset({"imf-weo"})) == trial
    assert (
        "missing ['oda-crs']"
        in check_setup(trial, expected=frozenset({"imf-weo", "oda-crs"})).error
    )
    assert "extra ['imf-weo']" in check_setup(trial, expected=frozenset()).error


@pytest.mark.parametrize(
    "change", [{"tools": ["Skill", "Bash"]}, {"mcp_servers": [{"name": "dfo"}]}, {"tools": []}]
)
def test_a_session_with_other_tools_is_lost(change):
    init, *rest = _lines("no_skill")
    trial = parse_stream([json.dumps(json.loads(init) | change), *rest])
    assert trial.error is None
    assert "not only Skill" in check_setup(trial, expected=LISTED).error


def test_personal_tuning_does_not_reach_the_session():
    dropped = (
        "CLAUDECODE",
        "CLAUDE_CODE_EFFORT_LEVEL",
        "SLASH_COMMAND_TOOL_CHAR_BUDGET",
        "MAX_THINKING_TOKENS",
    )
    kept = (
        "PATH",
        "ANTHROPIC_API_KEY",
        "CLAUDE_CONFIG_DIR",
        "CLAUDE_SECURESTORAGE_CONFIG_DIR",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "CLAUDE_CODE_CUSTOM_OAUTH_URL",
        "CLAUDE_CODE_CLIENT_CERT",
        "CLAUDE_CODE_CERT_STORE",
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_SKIP_BEDROCK_AUTH",
    )
    env = session_env(dict.fromkeys([*dropped, *kept], "x"))
    assert set(env) == {*kept, "CLAUDE_CODE_DISABLE_CLAUDE_MDS", "CLAUDE_CODE_DISABLE_AUTO_MEMORY"}


def test_a_prompt_that_looks_like_a_flag_stays_a_prompt():
    args = command("--help", plugin_dir=Path("p"), model="m", effort="low", debug_file=Path("d"))
    assert args[-2:] == ["--", "--help"]


def test_the_command_isolates_the_session():
    args = command("x", plugin_dir=Path("/p"), model="m", effort="low", debug_file=Path("d"))
    assert args == [
        "claude",
        "--print",
        *("--plugin-dir", "/p"),
        "--restricted",
        "--strict-mcp-config",
        *("--tools", "Skill"),
        *("--settings", '{"disableBundledSkills": true, "disableAllHooks": true}'),
        *("--model", "m"),
        *("--effort", "low"),
        *("--output-format", "stream-json"),
        "--verbose",
        "--no-session-persistence",
        *("--debug-file", "d"),
        *("--", "x"),
    ]


def _run(monkeypatch, script: str, *args: str, timeout_s: float = 20, expected=SKILLS_ON_DISK):
    """Run a Python script in place of Claude Code; its last argument is the debug file."""

    def fake(*_, debug_file: Path, **__) -> list[str]:
        return [sys.executable, "-c", script, *args, str(debug_file)]

    monkeypatch.setattr(host, "command", fake)
    return asyncio.run(
        host.run_prompt(
            "x",
            plugin_dir=Path(),
            model="m",
            effort="low",
            expected=expected,
            timeout_s=timeout_s,
        )
    )


REPLAY = "import sys; print(open(sys.argv[1]).read())"
RECORDED = str(FIXTURES / "three_skills.jsonl")
LISTED = frozenset(parse_stream(_lines("three_skills")).listed)


def test_a_session_missing_a_skill_is_lost(monkeypatch):
    assert _run(monkeypatch, REPLAY, RECORDED, expected=LISTED).error is None
    trial = _run(monkeypatch, REPLAY, RECORDED, expected=LISTED | {"another"})
    assert "missing ['another']" in trial.error


def test_a_shortened_listing_is_recorded(monkeypatch):
    warn = "; open(sys.argv[-1], 'w').write('[WARN] Skill listing over budget: 15 skills')"
    assert _run(monkeypatch, REPLAY + warn, RECORDED, expected=LISTED).listing_truncated
    assert not _run(monkeypatch, REPLAY, RECORDED, expected=LISTED).listing_truncated


def test_the_session_gets_the_isolation_environment(monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_EFFORT_LEVEL", "low")
    names = (
        "CLAUDE_CODE_DISABLE_CLAUDE_MDS",
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY",
        "CLAUDE_CODE_EFFORT_LEVEL",
    )
    script = f"import os, sys; sys.exit(str([os.environ.get(n) for n in {names}]))"
    assert _run(monkeypatch, script).error.endswith("['1', '1', None]")


def test_a_timeout_kills_the_session_and_keeps_what_it_did(monkeypatch, tmp_path):
    pid_file = tmp_path / "pid"
    script = (
        "import os, sys, time; print(open(sys.argv[1]).read(), flush=True);"
        "open(sys.argv[2], 'w').write(str(os.getpid())); time.sleep(60)"
    )
    started = time.monotonic()
    trial = _run(monkeypatch, script, RECORDED, str(pid_file), timeout_s=2, expected=LISTED)
    assert time.monotonic() - started < 20
    assert trial.error == "timed out after 2 s"
    assert trial.loaded[0] == "debt-sustainability"
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)


def test_stderr_explains_a_session_that_never_started(monkeypatch):
    trial = _run(monkeypatch, "import sys; sys.exit('please log in')")
    assert trial.error == "the session did not start; please log in"


def test_a_character_cut_by_the_timeout_is_not_a_crash(monkeypatch):
    script = (
        "import sys, time; sys.stdout.buffer.write(b'\\xe2\\x82'); sys.stdout.flush();"
        "open(sys.argv[-1], 'wb').write(b'\\xe2\\x82'); time.sleep(60)"
    )
    assert _run(monkeypatch, script, timeout_s=1).error == "timed out after 1 s"


def test_a_session_starts_in_an_empty_directory(monkeypatch):
    script = "import os, sys; sys.exit(f'{os.listdir()} {os.path.basename(os.getcwd())}')"
    assert _run(monkeypatch, script).error.endswith("[] cwd")


@pytest.mark.parametrize("name", ["imf-weo", "other-plugin:debt"])
def test_a_skill_from_outside_the_plugin_loses_the_session(name):
    init, *rest = _lines("no_skill")
    event = json.loads(init)
    event["skills"].append(name)
    trial = check_setup(parse_stream([json.dumps(event), *rest]), expected=LISTED)
    assert trial.error == f"skills listed differ: missing [], extra ['{name}']"


def test_a_session_that_fails_after_its_result_is_lost(monkeypatch):
    trial = _run(monkeypatch, REPLAY + "; sys.exit(3)", RECORDED, expected=LISTED)
    assert trial.error == "the session exited with status 3"


def _is_gone(pid: int) -> bool:
    """Wait up to 5 s for a process to end. A killed grandchild is reaped by init, not by us."""
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.1)
    return False


def test_cancelling_stops_the_session_and_what_it_started(monkeypatch, tmp_path):
    # A wrapper script on the PATH that starts the real process, as some installs do.
    pids = tmp_path / "pids"
    claude = tmp_path / "claude"
    claude.write_text(
        f"#!/bin/sh\nsleep 60 &\necho $$ $! > {pids}.new\nmv {pids}.new {pids}\nwait\n"
    )
    claude.chmod(claude.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")

    async def cancel_once_started() -> None:
        session = asyncio.create_task(
            host.run_prompt(
                "x", plugin_dir=Path(), model="m", effort="low", expected=LISTED, timeout_s=30
            )
        )
        while not pids.exists():
            await asyncio.sleep(0.05)
        session.cancel()
        with pytest.raises(asyncio.CancelledError):
            await session

    asyncio.run(asyncio.wait_for(cancel_once_started(), 20))
    assert all(_is_gone(int(pid)) for pid in pids.read_text().split())


def test_a_session_outlives_the_terminal(monkeypatch):
    script = "import os, sys; sys.exit(str(os.getpgrp() == os.getpid()))"
    assert _run(monkeypatch, script).error.endswith("True")
