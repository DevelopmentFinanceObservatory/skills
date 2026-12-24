# Skills evals

Tests whether the right skill loads for a prompt. Each case runs in headless Claude Code with this repository loaded as the `dfo` plugin, and the runner records which skills the model loads.

## Run it

You need [`uv`](https://docs.astral.sh/uv/), [`just`](https://github.com/casey/just) and a logged-in Claude Code. From `evals/`:

```bash
just setup
just check                              # lint, types and tests; calls no model
just run                                # every case, three trials each
just run --case 'imf-weo-*' --trials 1  # a selection
just run --max-cost 8                   # stop starting sessions at about $8
just page                               # HTML page of every local run
```

`just run` uses your own Claude login and its usage. If `ANTHROPIC_API_KEY` is set, Claude Code bills that key instead. A full run is 163 sessions, and Claude Code put the cost of one on Claude Sonnet 5.6 at about $6 in December 2026. A rerun starts from the beginning.

`--max-cost` stops new sessions once the finished ones have cost that many US dollars. Sessions already running finish, so a run can go over by up to `--concurrency` sessions. A session that reports no cost, such as one that timed out, counts as free, so the limit does not stop a run whose sessions all time out. A run stopped this way keeps its finished trials, prints no rates, writes no record and exits 2.

`--model` and `--effort` pick another model or effort level. The default effort is `medium`, Claude Code's own default for Sonnet 5.6. Sessions ignore your personal effort level and most variables that start with `CLAUDE`, except the ones a login needs. Variables that start with `ANTHROPIC_` still apply.

It prints pass rates by invocation, by source and by skill, then each trial that did not pass and any skill that no case covers. It exits 0 when every trial passed, 1 when one failed, 2 on a setup error, a crash, a stop signal or the cost limit, and 3 when nothing failed but a session was lost, for example to a rate limit or timeout. A short session runs first and stops the run if the login, the model or the plugin does not work. Lost sessions are left out of the rates.

One missed trial is enough to exit 1, and a borderline prompt can pass one run and miss in the next. Before a scheduled job relies on the exit code, give it a pass rate to compare with.

To keep a run going after the terminal closes, start it with `nohup uv run skills-evals`. `nohup just run` stops, because `just` does not pass the setting on.

Git ignores everything under `runs/`:

- `runs/outputs/<run id>.jsonl` gains a line as each trial finishes, with its loaded skills, answer, model, effort and skills commit. It survives an interrupted run.
- `runs/skills-triggering/<run id>/` is the `dfo-evals` run record, written at the end. An interrupted run has none.
- `runs/skills-triggering-selection/<run id>/` is the record of a run of some of the cases, kept apart so that full runs compare with full runs.

Do not edit a skill during a run. Each session reads the skills from disk, and the record names the commit the run started on.

## Add a case

Cases live in `cases/triggering.yaml`.

```yaml
- id: imf-weo-implicit-1
  invocation: implicit
  skill: imf-weo
  also_allowed: []
  prompt: Can I rank countries by last year's GDP growth using the World Economic Outlook?
  why: The latest actual year differs by country, which the skill explains.
```

- `invocation` is `explicit` (the prompt names the skill), `implicit` (it asks a question the skill covers), `contextual` (the question sits inside realistic, distracting detail) or `negative` (no skill should load).
- `skill` must load for the case to pass. A negative names none.
- `also_allowed` lists skills that may load too. Any other skill fails the case.
- `source` is `handwritten`, the default, or `user` for a real user question. This repository is public, so reword every user question first: change the country, the years and the phrasing, and keep the kind of request.
- `why` says why the expectation is right.

Every public skill needs at least one case, and CI fails without it. Skills described as "Load once X has been chosen" need prompts that name X or describe it, such as "the IMF's October forecasts" for the World Economic Outlook. Write some prompts without the usual acronyms, to test whether a skill recognises its subject.

One explicit case is enough. No explicit case has failed so far, and every session already checks that all the skills are listed, so an explicit case for each skill would cost more than it shows.

## What it does not measure

- Whether the answer is right. A model can answer well without loading a skill, and that trial still fails.
- The plugin with its MCP server connected, or beside other plugins. With data tools available, a question such as which countries are at high risk of debt distress could rightly be answered from data. Claude Code's own `doctor` and `plugin-authoring` skills stay listed, since no setting removes them. A session that lists any other skill from outside this repository, or has any tool but `Skill`, counts as lost.
- How often people ask each kind of question. In a sample of real questions few named a dataset, so most prompts for skills that load once a dataset is chosen are handwritten. Many were follow-ups that depend on earlier messages, and every prompt here starts a new session.
- The DFO assistant, where `search` names the skills.
- Whether the results page's comparison is like for like when the model or effort changed. Compare runs of one model at one effort level.
