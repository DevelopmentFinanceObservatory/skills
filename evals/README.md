# Skills evals

Tests whether the right skill loads for a prompt. Each case runs in headless Claude Code with this repository loaded as the `dfo` plugin, and the runner records which skills the model loads.

## Run it

You need [`uv`](https://docs.astral.sh/uv/), [`just`](https://github.com/casey/just) and a logged-in Claude Code. From `evals/`:

```bash
just setup
just check                              # lint, types and tests; calls no model
just run                                # every case, three trials each
just run --case 'imf-weo-*' --trials 1  # a selection
just page                               # HTML page of every local run
```

`just run` uses your own Claude login and its usage. If `ANTHROPIC_API_KEY` is set, Claude Code bills that key instead. `--model` picks another model.

It prints pass rates by invocation and by skill, then each trial that did not pass. It exits 0 when every trial passed, 1 when one failed, 2 on a setup error, a crash or a stop signal, and 3 when nothing failed but a session was lost, for example to a rate limit or timeout. A short session runs first and stops the run if the login, the model or the plugin does not work. Lost sessions are left out of the rates.

To keep a run going after the terminal closes, start it with `nohup uv run skills-evals`. `nohup just run` stops, because `just` does not pass the setting on.

Git ignores everything under `runs/`:

- `runs/outputs/<run id>.jsonl` gains a line as each trial finishes, with its loaded skills and answer. It survives an interrupted run.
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
- `why` says why the expectation is right.

Skills described as "Load once X has been chosen" need prompts that name X.

## What it does not measure

- Whether the answer is right. A model can answer well without loading a skill, and that trial still fails.
- The plugin with its MCP server connected, or beside other plugins. With data tools available, a question such as which countries are at high risk of debt distress could rightly be answered from data. Claude Code's own `doctor` and `plugin-authoring` skills stay listed, since no setting removes them. A session that lists any other skill from outside this repository counts as lost.
- How people use the DFO. The prompts are written by hand, and the contextual ones read like requests to a colleague. Replace them with real user questions as the set grows.
- The DFO assistant, where `search` names the skills.
- Whether the results page's comparison is like for like when the model changed. Compare runs of one model.
