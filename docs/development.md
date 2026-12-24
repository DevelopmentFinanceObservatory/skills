# Maintainer notes

Detail for the ONE Data team that publishes these skills. A contributor to a skill needs only [CONTRIBUTING.md](../CONTRIBUTING.md), which has the format and the checks.

## How skills reach an agent

Each skill is registered as a node in the DFO knowledge graph, carrying its front matter and the links to the graph nodes its `attachments.yaml` declares. The DFO AI harness consumes that registry. Any other agent loads the skills through the install routes in [README.md](../README.md).

The DFO docs hub publishes each skill as a page, with one child page per reference file and its first heading as the title. Renaming or deleting a skill or a reference file changes or removes a published page's address with no redirect, so a link to the old page from elsewhere breaks.

dfo-pipelines publishes skill text to the knowledge graph, which drops line breaks and joins the words on either side of one. This is why each paragraph and list item in a skill sits on one line.

## Graph attachments

dfo-pipelines reads each skill's `attachments.yaml`, checks that every entry resolves, and links the skill to each node, leaving the file itself out of the graph.

- `applies_to` lists ontology nodes whose series the skill explains, such as `dcid:CRSPurposeCode930`.
- `sources` lists the provenance node of each dfo-pipelines export the skill explains as a whole, such as `dcid:provenance/OECDCreditorReportingSystem`. A data-source skill such as `oda-crs` attaches here, and so reaches every series that export publishes.

An attachment covers the node's descendants in the ontology's own hierarchy, so a parent code stands for its children. A node that every series of a source carries adds nothing over the source itself, so it is not worth attaching.

## Categories

The docs hub reads `skills/categories.yaml` to group the skill pages, and shows the categories, and the skills within each, in the file's order. A domain's name follows the skill name format, and the hub shows it in sentence case, so `sovereign-debt` appears as "Sovereign debt".

## Plugin and ChatGPT package

The repository root is one plugin, `dfo`. `.claude-plugin/plugin.json` names it and lists no components, so Claude and Codex load every directory under `skills/` as a skill and load nothing from `internal/skills/` or `template/`. `.claude-plugin/marketplace.json` offers that plugin to a user who adds the repository as a plugin marketplace, also named `dfo`. A new skill under `skills/` needs no change to either file.

The root `plugin.json` and `mcp.json` describe the same plugin for ChatGPT's plugin directory. `.mcp.json` connects the DFO MCP server in the Claude plugin.

When skills change, raise `version` in `plugin.json` and `.claude-plugin/plugin.json` together, since each directory publishes an update only under a new version. Then run the build script, which writes `dist/dfo-chatgpt-plugin.zip` for upload. It checks the listing against OpenAI's limits and the two manifests against each other, and writes nothing if a check fails.

```bash
python scripts/build_chatgpt_plugin.py
```

## CI

`.github/workflows/validate-skills.yml` runs on every push to `dev` or `main` and on every pull request once it is ready for review. A draft pull request runs no job, and a new push to a pull request cancels its earlier run. The workflow has four jobs:

- `validate` runs the validator's tests and the validator.
- `evals` lints, type checks and tests the eval project under `evals/`. It calls no model. [evals/README.md](../evals/README.md) says how to run the evals themselves.
- `workflow-lint` runs actionlint and zizmor over `.github/`.
- `ci` passes only when the other three pass. It is the one check to require in the branch rulesets.

`validate` also compiles the DFO ontology and fails an `applies_to` entry that is not a node in it. It installs the compiler from the public `DevelopmentFinanceObservatory/ontology` repository at the commit named by `DFO_ONTOLOGY_REF` in the workflow file, with `--no-deps`. The compiler's dependencies and its build backend come from `requirements-ontology.txt`, which pins each one by version and hash. `pip check` fails the job when the compiler needs a package the file lacks.

To pick up ontology changes, move `DFO_ONTOLOGY_REF`, then compile `requirements-ontology.txt` again with uv. The command reads the commit from the workflow file, resolves for Linux as CI does, and leaves out any release younger than seven days.

```bash
ref=$(sed -nE 's/^[[:space:]]*DFO_ONTOLOGY_REF:[[:space:]]*"?([0-9a-f]{40})"?$/\1/p' .github/workflows/validate-skills.yml)
: "${ref:?DFO_ONTOLOGY_REF not found in the workflow file}"
{
  printf '%s\n' \
    "# The DFO ontology compiler's dependencies and build backend, pinned by hash." \
    "# CI installs these, then the compiler at DFO_ONTOLOGY_REF with --no-deps." \
    "# Compile again with the commands under CI in docs/development.md."
  printf 'dfo_ontology @ git+https://github.com/DevelopmentFinanceObservatory/ontology@%s\nuv_build>=0.11.29,<0.12\n' "$ref" \
    | uv pip compile - --quiet --python-version 3.13 --python-platform x86_64-unknown-linux-gnu --generate-hashes --no-emit-package dfo-ontology --exclude-newer "7 days" --no-header
} > requirements-ontology.txt
```

The `uv_build` range is the ontology's own `build-system.requires`. Copy it again if the ontology changes it, and change the matching `ignore` entry in `.github/dependabot.yml`, which keeps Dependabot inside that range. pip installs the compiler with `--no-build-isolation`, so pip skips the range check.

To run the ontology check locally, install the compiler the same way, compile the ontology, and pass the result to the validator.

```bash
ref=$(sed -nE 's/^[[:space:]]*DFO_ONTOLOGY_REF:[[:space:]]*"?([0-9a-f]{40})"?$/\1/p' .github/workflows/validate-skills.yml)
: "${ref:?DFO_ONTOLOGY_REF not found in the workflow file}"
pip install --require-hashes -r requirements-ontology.txt
pip install --no-deps --no-build-isolation "git+https://github.com/DevelopmentFinanceObservatory/ontology@$ref"
dfo-ontology compile --bench prod --output dfo.mcf
python scripts/validate_skills.py --ontology-mcf dfo.mcf
```

To lint the workflows locally, run the same pinned tools as `workflow-lint`.

```bash
docker run --rm --volume "$PWD:/repo" --workdir /repo rhysd/actionlint:1.7.12@sha256:b1934ee5f1c509618f2508e6eb47ee0d3520686341fec936f3b79331f9315667 -color
uvx zizmor==1.33.1 --offline .github
```

Dependabot proposes weekly updates to the workflow actions, both requirements files and `evals/uv.lock`. A version update waits until the release is seven days old. A Dependabot security update skips that wait, but `exclude-newer` in `evals/pyproject.toml` still holds a release back from `evals/uv.lock` for three days. The comment there says how to let one package through. The compile command applies the same seven-day gate to a manual refresh, so a security fix younger than that needs a shorter `--exclude-newer`. Dependabot ignores the actionlint image digest and the zizmor version, which sit inside `run:` commands, so bump those two by hand, in the workflow and in the commands above. The uv version in the `evals` job is also bumped by hand. Take the digest from `docker buildx imagetools inspect rhysd/actionlint:<version>`.

## What the validator enforces

`scripts/validate_skills.py` checks the skills under `skills/` and `internal/skills/`. It errors on:

- a front matter field outside the Agent Skills specification, a `license` that is missing or is not `CC-BY-4.0`, a description containing a line break, or a YAML anchor or alias;
- a skill directory or front matter name that is outside the skill name format, equal to an id the Skills API reader reserves (`healthz`), or present under both roots;
- a pointer in `SKILL.md` written as a bare path outside a Markdown link, a pointer that fails to resolve, an orphaned reference file, or a reference file that names another reference file by bare filename;
- a soft line break in the prose of a skill or reference file;
- a symlink, a file other than `SKILL.md`, `attachments.yaml` and Markdown under `references/`, a file over 256 KiB or not valid UTF-8, more than 50 reference files, or a path longer than 512 characters;
- an `attachments.yaml` that is missing, malformed, or breaks the attachment rules;
- a `skills/categories.yaml` that is missing, malformed, or breaks the category rules, including a directory under `skills/` that it leaves out;
- a directory under either root whose name starts with `_`, a file other than `skills/categories.yaml` directly under either root, `skills/`, `internal/` or `internal/skills/` being a symlink, or anything under `internal/` other than `skills/`.
- a `shared-rules/` directory that is a symlink or holds anything other than non-empty UTF-8 `<rule-id>.md` files, a marked copy of a shared rule that differs from its source, names a rule with no source or an id outside the skill name format, or leaves its markers unpaired, a line that looks like a marker without matching the marker form, or a source that no skill copies.

It warns, without failing, on a front matter field outside what CONTRIBUTING.md documents and on a long reference file with no contents list.
