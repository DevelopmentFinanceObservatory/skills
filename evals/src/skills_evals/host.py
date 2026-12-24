"""Run one prompt in headless Claude Code with the skills plugin and read what it loaded.

Each session starts in an empty directory with the Skill tool alone, so a skill reaches the
model only through the plugin's listing. Personal settings, most environment variables
that start with CLAUDE, CLAUDE.md files, memory, hooks, MCP servers and Claude Code's bundled skills are off, except the built-in ``doctor`` and
``plugin-authoring``, which no setting removes. The session uses the caller's own Claude
login.
"""

import asyncio
import contextlib
import json
import os
import signal
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Final

PLUGIN: Final = "dfo"
_PREFIX: Final = f"{PLUGIN}:"
# Claude Code lists these in every session, and no setting removes them.
_BUILT_IN_SKILLS: Final = frozenset({"doctor", "plugin-authoring"})
_SETTINGS: Final = {"disableBundledSkills": True, "disableAllHooks": True}
_ISOLATION_ENV: Final = {
    "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
}
# Inherited variables that change how a session behaves, by prefix. A run started from inside
# Claude Code also inherits that session's own.
_DROPPED_ENV: Final = ("CLAUDE", "SLASH_COMMAND_TOOL_CHAR_BUDGET", "MAX_THINKING_TOKENS")
# The ones a session needs to log in or to reach its provider.
_LOGIN_ENV: Final = (
    "CLAUDE_CONFIG_DIR",
    "CLAUDE_SECURESTORAGE_CONFIG_DIR",
    "CLAUDE_CODE_OAUTH_",
    "CLAUDE_CODE_CUSTOM_OAUTH_URL",
    "CLAUDE_CODE_CLIENT_",
    "CLAUDE_CODE_CERT_STORE",
    "CLAUDE_CODE_USE_",
    "CLAUDE_CODE_SKIP_",
)
_TOOL: Final = "Skill"
# What Claude Code logs when the listing exceeds its budget and it cuts descriptions.
_TRUNCATION_WARNING: Final = "Skill listing over budget"
_STDERR_TAIL: Final = 500
_LINE_HEAD: Final = 80


@dataclass(frozen=True)
class Trial:
    """What one session did.

    Attributes:
        loaded: Skills the model loaded, in order, without the plugin prefix.
        refused: Skills the model called and Claude Code did not load.
        listed: The plugin's skills the session offered, without the prefix.
        foreign: Other skills the session offered, beyond Claude Code's own two.
        tools: The tools and MCP servers the session had.
        text: The final answer.
        cost_usd: Claude Code's estimate in nominal USD, or None when it gave none.
        cli_version: The Claude Code version, or None when the session never started.
        listing_truncated: Claude Code cut skill descriptions to fit its listing budget.
        error: Why the session measures the environment rather than the skills, or None.
    """

    loaded: tuple[str, ...] = ()
    refused: tuple[str, ...] = ()
    listed: tuple[str, ...] = ()
    foreign: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()
    text: str = ""
    cost_usd: float | None = None
    cli_version: str | None = None
    listing_truncated: bool = False
    error: str | None = None


def parse_stream(lines: Iterable[str]) -> Trial:
    """Read a session's ``stream-json`` output.

    Args:
        lines: One JSON event per line.

    Returns:
        The trial, with ``error`` set when the session did not start or finish cleanly, or
        when its output is not in the expected form.
    """
    try:
        return _read_events(lines)
    except (AttributeError, KeyError, TypeError) as error:
        return Trial(error=f"unexpected event in the output: {error!r}")


def _read_events(lines: Iterable[str]) -> Trial:
    """Read the events. One in an unexpected form raises."""
    init: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    calls: dict[str, str] = {}
    outcomes: dict[str, bool] = {}
    broken: str | None = None
    for line in lines:
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            broken = f"output line is not JSON: {line[:_LINE_HEAD]!r}"
            continue
        match event.get("type"):
            case "system" if event.get("subtype") == "init":
                init = event
            case "assistant":
                calls.update(_skill_calls(event))
            case "user":
                outcomes.update(_tool_outcomes(event))
            case "result":
                result = event
    if init is None:
        return Trial(error=broken or "the session did not start")
    return Trial(
        loaded=_unique(name for call, name in calls.items() if outcomes.get(call) is True),
        refused=_unique(name for call, name in calls.items() if outcomes.get(call) is False),
        listed=tuple(
            name.removeprefix(_PREFIX) for name in init["skills"] if name.startswith(_PREFIX)
        ),
        foreign=tuple(
            name
            for name in init["skills"]
            if not name.startswith(_PREFIX) and name not in _BUILT_IN_SKILLS
        ),
        tools=(*init["tools"], *(f"mcp:{server['name']}" for server in init["mcp_servers"])),
        text=(result or {}).get("result") or "",
        cost_usd=(result or {}).get("total_cost_usd"),
        cli_version=init["claude_code_version"],
        error=broken or _result_error(result) or _call_error(calls, outcomes),
    )


def _result_error(result: dict[str, Any] | None) -> str | None:
    """Return why a session's result event is not a clean finish, or None when it is."""
    if result is None:
        return "the session ended without a result"
    if result["subtype"] != "success":
        return f"{result['subtype']}: {result.get('result') or 'no detail'}"
    return (result.get("result") or "no detail") if result.get("is_error") else None


def _call_error(calls: Mapping[str, str], outcomes: Mapping[str, bool]) -> str | None:
    """Return why the Skill calls cannot be read, or None when they can.

    A change in how Claude Code reports calls would otherwise look like nothing loading.
    """
    if any(call not in outcomes for call in calls):
        return "a Skill call has no result"
    if any(outcomes[call] and not name for call, name in calls.items()):
        return "a Skill call that succeeded names no skill"
    return None


def _unique(names: Iterable[str]) -> tuple[str, ...]:
    """Return the names once each, in first-seen order."""
    return tuple(dict.fromkeys(names))


def _blocks(event: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    """Return a message event's content blocks of one type."""
    content = event["message"]["content"]
    # A message of plain text holds a string in place of blocks.
    return [] if isinstance(content, str) else [b for b in content if b["type"] == kind]


def _skill_calls(event: dict[str, Any]) -> dict[str, str]:
    """Return the skill each Skill call names, without the plugin prefix, by call id."""
    return {
        block["id"]: str(block["input"].get("skill", "")).removeprefix(_PREFIX)
        for block in _blocks(event, "tool_use")
        if block["name"] == _TOOL
    }


def _tool_outcomes(event: dict[str, Any]) -> dict[str, bool]:
    """Return whether each tool call an event answers succeeded, by call id."""
    return {
        block["tool_use_id"]: not block.get("is_error", False)
        for block in _blocks(event, "tool_result")
    }


def check_setup(trial: Trial, *, expected: frozenset[str]) -> Trial:
    """Mark a trial as failed unless the session had the Skill tool alone and the expected skills.

    A plugin that failed to load would otherwise pass every negative case, and a skill from
    elsewhere could load in place of the plugin's. A data tool would change when skills load.
    """
    if trial.error is not None:
        return trial
    if trial.tools != (_TOOL,):
        return replace(trial, error=f"the session had tools {list(trial.tools)}, not only {_TOOL}")
    if set(trial.listed) == expected and not trial.foreign:
        return trial
    missing = sorted(expected - set(trial.listed))
    extra = sorted((set(trial.listed) - expected) | set(trial.foreign))
    return replace(trial, error=f"skills listed differ: missing {missing}, extra {extra}")


def session_env(inherited: Mapping[str, str]) -> dict[str, str]:
    """Return the environment for a session, without the caller's Claude Code tuning."""
    kept = {
        name: value
        for name, value in inherited.items()
        if not name.startswith(_DROPPED_ENV) or name.startswith(_LOGIN_ENV)
    }
    return kept | _ISOLATION_ENV


def command(
    prompt: str, *, plugin_dir: Path, model: str, effort: str, debug_file: Path
) -> list[str]:
    """Return the Claude Code command for one isolated session."""
    return [
        "claude",
        "--print",
        "--plugin-dir",
        str(plugin_dir.resolve()),
        "--restricted",
        "--strict-mcp-config",
        "--tools",
        _TOOL,
        "--settings",
        json.dumps(_SETTINGS),
        "--model",
        model,
        "--effort",
        effort,
        "--output-format",
        "stream-json",
        "--verbose",
        "--no-session-persistence",
        "--debug-file",
        str(debug_file),
        "--",
        prompt,
    ]


async def run_prompt(
    prompt: str,
    *,
    plugin_dir: Path,
    model: str,
    effort: str,
    expected: frozenset[str],
    timeout_s: float,
) -> Trial:
    """Run one prompt in a fresh session.

    Args:
        prompt: The user's message.
        plugin_dir: Root of the skills repository.
        model: Claude model id.
        effort: Claude Code effort level, such as ``high``.
        expected: The skills the session must list.
        timeout_s: Seconds before the session is killed.

    Returns:
        The trial. A login, rate limit, timeout or plugin fault sets its ``error``.

    Raises:
        FileNotFoundError: ``claude`` is not on the PATH.
    """
    with tempfile.TemporaryDirectory(prefix="skills-evals-") as temp:
        cwd = Path(temp) / "cwd"
        cwd.mkdir()
        debug_file = Path(temp) / "debug.log"
        args = command(
            prompt, plugin_dir=plugin_dir, model=model, effort=effort, debug_file=debug_file
        )
        stdout, stderr = Path(temp) / "stdout", Path(temp) / "stderr"
        status = await _execute(args, cwd=cwd, stdout=stdout, stderr=stderr, timeout_s=timeout_s)
        # A killed session can end inside a multi-byte character.
        trial = parse_stream(stdout.read_text(encoding="utf-8", errors="replace").split("\n"))
        if status is None:
            trial = replace(trial, error=f"timed out after {timeout_s:g} s")
        elif status and trial.error is None:
            trial = replace(trial, error=f"the session exited with status {status}")
        detail = stderr.read_text(encoding="utf-8", errors="replace").strip()
        if trial.error is not None and detail:
            trial = replace(trial, error=f"{trial.error}; {detail[-_STDERR_TAIL:]}")
        log = (
            debug_file.read_text(encoding="utf-8", errors="replace") if debug_file.is_file() else ""
        )
        trial = replace(trial, listing_truncated=_TRUNCATION_WARNING in log)
        return check_setup(trial, expected=expected)


async def _execute(
    args: Sequence[str], *, cwd: Path, stdout: Path, stderr: Path, timeout_s: float
) -> int | None:
    """Run a command with its output in files, and return its exit status, or None if too slow.

    The output goes to files so that a session killed at the timeout keeps what it wrote. The
    command leads a process group of its own, so a closing terminal does not reach it and
    stopping it also stops what it started.
    """
    with stdout.open("wb") as out, stderr.open("wb") as err:
        process = await asyncio.create_subprocess_exec(
            *args,
            cwd=cwd,
            env=session_env(os.environ),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=out,
            stderr=err,
            start_new_session=True,
        )
        try:
            return await asyncio.wait_for(process.wait(), timeout_s)
        except TimeoutError:
            return None
        finally:
            if process.returncode is None:
                # It can exit on its own just before the signal.
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(process.pid, signal.SIGKILL)
                await process.wait()
