---
name: dfo
description: How to use the Development Finance Observatory's MCP tools, from search to a cited figure or chart. Covers the order of calls, which ids each call takes, how to read a digest and a refusal, and which source skill to load. Load before the first DFO tool call.
license: CC-BY-4.0
metadata:
  dfo-advertised: "true"
---

# Using the Development Finance Observatory

The Development Finance Observatory (DFO) serves aid, debt, investment and economic data from the OECD, the World Bank, the IMF and other publishers. The rows stay on the server. Each tool answers with a digest, a short text that names what it found, its coverage, units, statistics and source, and the handle the next call takes.

The tools:

- `search` turns a question into dataset definitions, each named by a `spec_id`.
- `get_data` fetches a definition as a frame.
- `filter`, `aggregate`, `rank`, `share_of`, `growth`, `compare` and `join` take frames and return a new frame.
- `describe_frame` lists a frame's dimensions and values, `write_component` turns a frame into a chart, table or card, and `describe_component` reads a component back.
- `describe` explains graph ids, `sources` lists the datasets DFO holds, `get_skill` loads a skill, and `export_data` writes a frame to a file behind a lasting link.

[references/operations.md](references/operations.md) has each tool's arguments and worked calls. Read it before the first analysis or chart call.

## From question to cited figure

1. Call `search` with the user's own words, one part per measure. Each part returns a `spec_id` or candidates to choose from, and the digest names the source skills that apply.
2. Read the search digest. A sentence says what each spec measures, and a `Scope choice` line names the option search took on an axis where the dataset offers more than one.
3. Call `get_data` on each `spec_id`. Its digest gives the coverage, the statistics, any held-back years, the source line and the frame reference.
4. Run analysis tools on the frame. Each result is a new frame with its own reference and digest.
5. Chart a frame with `write_component` when a picture helps.
6. Answer with figures the digests printed, and cite the source line.

A question about the catalogue itself, such as which datasets exist, who publishes them or how far back they go, goes to `sources`.

## Identifiers

Use only ids a result printed. A guessed dcid refuses `node_not_held`, and a guessed argument name refuses `request_invalid`.

- A `spec_id` is `spec_` and 32 hex characters, and names a dataset definition. `get_data` with a changed `scope` mints a new definition under a new `spec_id`, and later calls use the one it returns.
- A frame reference is the pair `{spec_id, content_version}`, printed on the digest line that ends "pass both to downstream tools". A fetched frame's pair starts `spec_` and `cv_`, and an analysis result's pair starts `ops_` and `ocv_`.
- A dcid such as `country/KEN` comes from a digest, a refusal's candidates, or `describe`.
- A chart's `component_id` and `write_token` come from the reply that created it. Anyone holding the token can revise the chart, so keep it out of the reply to the user.

## Reading a digest

- Totals and members. A named population, such as "all donors" or "Africa", binds the source's published total. The sum of its members can differ from that total. Where the source publishes no total, search reports `whole_total_unpublished` and returns the members. Say which of the two a figure is.
- Group totals in a frame. A flow frame marks each provider and recipient as `party`, `residual` or `total` (a group total such as DAC Countries Total) in its `financingProvider_party_kind` and `financingRecipient_party_kind` columns. Where members sit beside a group total, `rank`, `aggregate` and `share_of` leave the total out and name it among the exclusions.
- Scope choices. A `Scope choice` line names the option search took, such as net or gross disbursements, or bilateral flows or flows that include core contributions to multilateral agencies, and counts the other options. To take another option, search again with the user's words for it in `variable`. Name the option in the reply.
- Held-back years. Partly reported and projected years are left out by default, and a `held:` line names them. They are served when the user names those years or asks about projections, through a `scope.window` range with `"include": ["partial"]` or `["projected"]`.
- Measure breaks. A `Components:` line that says "The measure changes between" two years means a change across those years compares two measures.
- Units. `get_data` statistics are rounded to thousands (`k`), millions (`m`) or billions (`b`) in the frame's unit, so `125.4m` is 125.4 million. A share is in `Percent`, where 5.3 means 5.3%.
- Place levels. A spec that names no place covers every level, from the world and regions down to countries and their subdivisions. `rank`, `aggregate` and `share_of` refuse `place_levels_mixed` on such a frame until the call sets `place_level`, such as `"Country"`.

## Refusals

A refusal carries `code`, `retry_mode` and `fix`. A `request_invalid` refusal lists each fault in `fix.problems` and the tool's arguments in `fix.accepted`.

- `correct_and_retry`: change the call as `fix` says and send it again.
- `retry_after_delay`: wait `retry_after_s` seconds, then send the same call. `operation_still_processing` means a build is running.
- `refresh_then_retry`: fetch again what the refusal names, then retry with the new handle.
- `do_not_retry`: take another route or tell the user.

`entity_ambiguous` and `source_ambiguous` list candidates. Ask the user which one they mean, then send that candidate's `dcid` or `ref` in the next call.

## Recipes

- A share of a total is `share_of`. The total needs its own frame: search for "all donors" as a second part, fetch it, and pass it as `denominator_frame_ref`. Within one frame, a `share_of` with no `denominator_entity` divides by the sum of every row on that side except group totals, which can differ from the published total.
- A change over a window is `growth`.
- The top N is `rank` with `limit`.
- A total per group and year is `aggregate` with `time_period` in `group_by`.
- The difference between two series of one measure is `compare`.
- Two measures side by side for one place is `join`.

## Citing

A figure in a reply names its measure, basis, unit and years, and quotes the `Source:` line of the `get_data` digest. A derived figure cites the frames it came from. Quote only numbers a digest or a component's table printed. To read one year's values, `filter` to that year, and the digest lists the rows it kept. `export_data` with `bundle: true` adds a README, `datapackage.json` and `CITATION.cff` beside the data.

## Source skills

`search` names the source skills that fit each answer, and `get_skill` loads one by its id. Load a skill when a figure depends on how its source counts. Where a skill and a digest disagree about what DFO holds, the digest is current.

- `oda-dataset-selection`: choosing among DAC1, DAC2A, the CRS and the other aid datasets.
- `oda-measures`: gross, net, grant equivalent, commitments and constant prices.
- `oda-concepts`: ODA/GNI and the 0.7% target, Core ODA, and donor groups.
- `oda-channels`: bilateral and multilateral aid, earmarked funding, and channels.
- `oda-dac1`, `oda-dac2a`, `oda-dac2b`, `oda-crs` and `oda-imputed-multilateral-sectors`: once that dataset answers the question.
- `debt-concepts`: any public, external or domestic debt question, beside the source skill.
- `debt-ids`: World Bank International Debt Statistics.
- `debt-profile`: what a country owes, to whom, and what it pays.
- `debt-sustainability`: debt sustainability ratings, distress risk and thresholds.
- `imf-weo`: IMF World Economic Outlook figures and projections.
