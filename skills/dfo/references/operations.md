# DFO tool calls

## Contents

- Search
- Get data
- Analysis tools
- Charts
- Other tools

The arguments and worked calls for each DFO tool. The ids in the examples (`spec_…`, `cv_…`, `ops_…`) stand for the ones your own results print. Column names come from the frame: `financingProvider` and `financingRecipient` on a flow frame (aid, debt), `observationAbout` on a place frame (GDP, population), and `time_period`, `stat_var` and `unit` on both. `describe_frame` lists a frame's dimensions and values.

The running example is "What share of ODA to Kenya comes from Germany, and how has it changed since 2015?"

## Search

`search` takes `parts`, one per measure, each in the user's words:

- `variable`: what is measured. Commitments, gross or net disbursements go here when the user said them.
- `entities`: `{text, role?}` per place or party. `role` says which side of a flow the entity is on, as a word such as `from`, `donor` or `creditor` for the giving side and `to`, `recipient` or `debtor` for the receiving side. `members: true` asks for each member of a set, so "African countries" is `{"text": "Africa", "members": true}`. `name` or `dcid`, one of the two, separates two places written alike.
- `time`: `"2020"`, `"2015 to 2024"`, `"since 2015"`, `"between 2015 and the latest"` or `"latest"`.
- `unit`: a unit the user stated, such as `"constant 2023 US dollars"`. Leave it out otherwise.
- `open_roles`: a side the user wants member by member, such as `["donor"]` for "which donors" or "top donors". A total across a side sends no `open_roles` and names the population as an entity ("all donors").
- `operations`: `{verb, phrase, over?}`, where `verb` is one of `rank`, `aggregate`, `growth`, `share_of`, `explain`, `forecast` and `report`, and `over` is one of `place`, `origin`, `destination`, `category` and `year`. An operation over a flow side opens that side, so a published total stands in only where no operation runs over its side.
- `sources`: a publisher or dataset the user named, as `{text, exclude?}`. `source_code`: an indicator code the user or a skill gave.
- `separate: true` on each part of a comparison, so search keeps apart parts that differ in one place or category.

To have search read one question itself, leave `parts` out and send `raw_query`.

A `role_text_not_recognised` or `time_text_not_parsed` warning means that field needs one of the forms above.

## Get data

`get_data(spec_id, scope?, stat_vars?, without_party_totals?, breakdown?)`.

- `scope.entities`, `scope.window` and `scope.facets` each replace that whole member. To add Ghana beside Togo with France as provider, send `{"provider": ["France"], "recipient": ["Togo", "Ghana"]}`. Sending `{"recipient": ["Togo", "Ghana"]}` alone drops France, and `{}` clears every entity.
- `scope.window`: `{"kind": "range", "start_year": 2015, "end_year": 2024}`, with `"include": ["partial"]` or `["projected"]` for held-back years the user asked about.
- `scope.facets`: `{"provenance": {"ref": "..."}}`, or the same shape under `unit` or `measurementMethod`, with a ref from the search digest's facet options.
- `stat_vars`: `"separate"` (the default) keeps one series per StatVar, and `"sum"` totals the family.
- `without_party_totals: true` leaves group totals out of each side the spec names no party on, so the members can be ranked or compared.
- `breakdown`: `{"code_system": "crsPurpose", "level": 0}` rolls a CRS family up to its top-level sector groups.

## Analysis tools

Each analysis tool takes `frame_ref` as `{spec_id, content_version}` and returns a new frame reference. A bare `{spec_id}` also works, and the server fetches the data itself.

### Share of a total

Search for the numerator and the whole as two separate parts, so each binds its own total:

```json
{
  "parts": [
    {
      "variable": "ODA",
      "entities": [
        { "text": "Germany", "role": "from" },
        { "text": "Kenya", "role": "to" }
      ],
      "time": "since 2015",
      "separate": true
    },
    {
      "variable": "ODA",
      "entities": [
        { "text": "all donors", "role": "from" },
        { "text": "Kenya", "role": "to" }
      ],
      "time": "since 2015",
      "separate": true
    }
  ]
}
```

Call `get_data` on each `spec_id`, then:

```text
share_of {"frame_ref": {"spec_id": "spec_…de", "content_version": "cv_…"},
          "denominator_frame_ref": {"spec_id": "spec_…all", "content_version": "cv_…"}}
```

The result is one series in `Percent`. To divide two slices of one frame, bind each side with `numerator_entity` and `denominator_entity`, such as `{"financingProvider": "country/DEU"}`. Read each digest's `Scope choice` lines and name the basis in the reply, such as "Germany's bilateral net ODA as a share of net ODA from all donors". `numerator_by` gives one share per key, such as one per donor.

### Change over a window

```text
growth {"frame_ref": {"spec_id": "ops_…", "content_version": "ocv_…"},
        "window_start": "2015", "window_end": {"anchor": "latest", "offset": 0},
        "change": "absolute"}
```

`relative` (the default) gives the percentage change across the window. `absolute` gives the difference in the input's unit, which over a share is percentage points. `entity_by: ["financingProvider"]` computes one change per donor. An entity with no row in either end year is left out as `endpoint_missing`. A frame whose rows hold a span such as `2018/2022`, which `aggregate` and `rank` return, refuses `derived_input_unusable`. Run `growth` on the frame that result came from.

### Top donors to a recipient

Search with the donor side open and the rank named:

```json
{
  "parts": [
    {
      "variable": "ODA",
      "entities": [{ "text": "Kenya", "role": "to" }],
      "open_roles": ["donor"],
      "operations": [
        { "verb": "rank", "phrase": "top 5 donors", "over": "origin" }
      ]
    }
  ]
}
```

Then:

```text
rank {"frame_ref": {"spec_id": "spec_…", "content_version": "cv_…"}, "rank_by": ["financingProvider"],
      "aggregation": "sum", "window_start": {"anchor": "latest", "offset": 0},
      "window_end": {"anchor": "latest", "offset": 0}, "limit": 5}
```

Group totals such as DAC Countries Total are left out and named among the exclusions. `partition_by: ["financingRecipient"]` ranks the donors of each recipient on its own. `per_period: true` ranks each year on its own.

### Top countries on a place frame

A spec that names no place holds every level of place, so set the level:

```text
rank {"frame_ref": {"spec_id": "spec_…", "content_version": "cv_…"}, "rank_by": ["observationAbout"],
      "aggregation": "sum", "window_start": {"anchor": "latest", "offset": 0},
      "window_end": {"anchor": "latest", "offset": 0}, "limit": 10, "place_level": "Country"}
```

`aggregate` and `share_of` take `place_level` too. To narrow the frame first, call `filter` with `{"kind": "place_level", "column": "observationAbout_type", "level": "Country"}`. A `place_level_side_unnamed` refusal lists the frame's place-type columns. Filter on one of them, then repeat the call without `place_level`.

### Total per group and year

```text
aggregate {"frame_ref": {"spec_id": "spec_…", "content_version": "cv_…"}, "aggregation": "sum",
           "group_by": ["time_period"]}
```

Over a frame of each African country (`{"text": "Africa", "members": true}`), this is the sum of the members, which can differ from the source's own Africa total. With `time_period` left out of `group_by`, the rows collapse into one span such as `2015/2024`. A frame that holds several StatVars is summed over them unless `group_by` names `stat_var`.

### Filter rows

```text
filter {"frame_ref": {"spec_id": "spec_…", "content_version": "cv_…"},
        "predicates": [{"kind": "ordered_threshold", "column": "time_period", "op": "eq", "value": "2020"}]}
```

The predicates are `ordered_threshold` (`column`, `op` of `gt`, `gte`, `lt`, `lte`, `eq` or `ne`, and `value`), `category_match` (`column`, `values`) and `place_level` (`column`, `level`). A row stays when it passes every predicate, and the digest lists the rows kept. `category_match` on `unit` narrows a frame that holds several units.

### Difference of two series

```text
compare {"frame_ref": {"spec_id": "spec_…de", "content_version": "cv_…"},
         "right_frame_ref": {"spec_id": "spec_…fr", "content_version": "cv_…"}}
```

`delta` is right minus left in each period both sides hold. `operation: "sum"` adds the two sides. Two slices of one frame use `left_entity` and `right_entity`. For two different measures of one place, use `join`, with `join_keys` and `right_keys` to pair a column such as `observationAbout` with `financingRecipient`.

### Units

A `unit_heterogeneous` refusal lists the frame's units in `fix.units`. Pass one as the tool's `unit` argument, or as `numerator_unit`, `denominator_unit`, `left_unit` or `right_unit` where the tool takes two sides. A `share_of` across two different units refuses and names `operation: "quotient"`, which divides one measure by another, such as GDP per person.

## Charts

Read the frame's dimensions with `describe_frame`, then:

```text
write_component {"intent": {"type": "line_chart",
  "frame_ref": {"spec_id": "spec_…de", "content_version": "cv_…"},
  "select": {"financingProvider": "country/DEU", "financingRecipient": "country/KEN"},
  "title": "German ODA to Kenya"}}
```

The types are `line_chart`, `bar_chart`, `stat_card`, `table`, `note_narration` and `source_card`. The first four take `type`, `frame_ref` and `select`, with an optional `window` and `title`. `note_narration` takes `type` and `text`, and `source_card` takes `type` and `frame_ref`. The keys and values in `select` are the frame's own dimension names and values, as `describe_frame` lists them.

The reply leads with a Markdown table of the component's data, except where the client draws the component as an interactive view. To edit a component, send `component_id`, `write_token` and an `intent` that holds only the fields that change. Objects in the patch merge into the stored intent, arrays replace, and `null` clears a field. `describe_component` with `component_id` and an optional `revision` reads a component back.

## Other tools

- `describe {"ids": ["country/KEN"]}` explains up to eight ids read from a digest.
- `describe_frame {"frame_ref": {...}, "dimension": "financingProvider"}` lists a frame's dimensions, their values and the periods it covers.
- `sources {}` lists every dataset DFO holds, and `sources {"ref": "..."}`, with a ref the catalogue names, returns one dataset's documentation.
- `export_data {"frame_ref": {...}, "format": "csv", "bundle": true}` returns a lasting public link to the file. The formats are `csv`, `xlsx` and `parquet`.
- `get_skill {"skill_id": "oda-dac2a"}` loads a skill, and adding `path` loads one of its files. A long file comes in pages, and each page's closing line gives the `offset` and `digest` that read on.
