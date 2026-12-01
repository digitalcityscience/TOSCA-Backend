# Simulation results in GeoStories

The contract for structured, non-map simulation results in GeoStories: the dataset and view schemas, and how a result appears in the story content.

A simulation package declares a versioned dataset and zero or more compatible views. A presentation binds one published table output to one validated view. A `simulationResult` Editor.js block places that presentation in the story; its position among text, images and map-scene anchors is the display order.

## Authentication

Results are read through the story detail and the run and comparison detail endpoints, so their [visibility rules](geostories.md#authentication) apply. Nothing here needs its own credentials.

## Endpoints

| Method and path | What it returns |
| --- | --- |
| `GET /api/v1/stories/{story_uuid}/` | `simulationResult` blocks with an expanded `presentation`. |
| `GET /api/v1/geosimulations/runs/{run_id}/` | Table outputs with `data` and `views`. |
| `GET /api/v1/geosimulations/comparisons/{id}/` | Table outputs with `data` and `views`. |

Presentations are authored in the Django admin and are not writable through the API.

## Response shape

### Dataset contract v1

The API always returns the canonical form below for `kind: "table"`. Imports may still provide the legacy `{columns, rows}` form; the backend normalizes it when saving.

```json
{
  "schema_version": 1,
  "profile": "timeseries",
  "fields": [
    {
      "key": "time",
      "label": "Time",
      "type": "datetime",
      "semantic": "time"
    },
    {
      "key": "cyclists",
      "label": "Cyclists",
      "type": "number",
      "semantic": "measure",
      "unit": "cyclists/h"
    }
  ],
  "columns": ["time", "cyclists"],
  "rows": [
    ["2026-10-20T08:00:00Z", 120.5],
    ["2026-10-20T09:00:00Z", 147.0]
  ]
}
```

#### Dataset fields

| Property | Contract |
| --- | --- |
| `schema_version` | `1` |
| `profile` | `tabular`, `metric_set`, `timeseries`, or `comparison` |
| `fields` | Non-empty array; keys are unique and ordered |
| `columns` | Same keys and order as `fields`; retained for positional-row compatibility |
| `rows` | Arrays with exactly one value per field |

Field properties:

| Property | Contract |
| --- | --- |
| `key` | Non-empty stable machine key |
| `label` | Human-readable label |
| `type` | `string`, `integer`, `number`, `boolean`, or `datetime` |
| `semantic` | `dimension`, `measure`, `time`, `metric`, `unit`, `baseline`, `candidate`, `delta`, or `percent_change` |
| `unit` | Optional string, for example `km`, `s`, or `cyclists/h` |

`null` is valid for every field. Non-null row values must match the declared type. Datetimes are ISO-8601 strings. A `number` accepts integers or floating-point values; booleans are not numbers.

#### Legacy inference

For a legacy table such as:

```json
{"columns": ["metric", "value", "unit"], "rows": [["agents", 1000, "count"]]}
```

the backend infers:

- profile `metric_set` when both `metric` and `value` exist;
- field types from non-null values;
- `metric`, `unit`, `time`, `measure`, and `dimension` semantics from the profile, key, and type;
- title-cased labels from field keys.

Producers should declare fields explicitly for stable labels, units, and semantics.

### View contract v1

Every view has `type` and `version: 1`. Field references are validated against the dataset at import time and again when a story presentation is saved.

#### Table

```json
{
  "type": "table",
  "version": 1,
  "columns": ["district", "trips", "mean_duration_min"],
  "sort": {"field": "trips", "direction": "descending"}
}
```

`columns` is optional and defaults to all fields. `sort.direction` is `ascending` or `descending`.

#### Metric grid

```json
{
  "type": "metric_grid",
  "version": 1,
  "metrics": ["agents", "mean_trip_time_min"]
}
```

This requires profile `metric_set` and fields named `metric` and `value`. An optional `unit` field or a unit on the value field is displayed. `metrics` filters and orders the metric keys; omission shows every row.

#### Bar chart

```json
{
  "type": "bar_chart",
  "version": 1,
  "category": "district",
  "series": [
    {"field": "baseline", "label": "Before", "color": "#64748b"},
    {"field": "candidate", "label": "After", "color": "#2563eb"}
  ]
}
```

`category` references any field. Every series field must be numeric.

#### Line chart

```json
{
  "type": "line_chart",
  "version": 1,
  "x": "time",
  "series": [
    {"field": "cyclists", "color": "#2563eb", "axis": "primary"},
    {"field": "delay_s", "color": "#dc2626", "axis": "secondary"}
  ]
}
```

`x` must reference a datetime, integer, or number field. Series fields must be numeric. `axis` is optional and is `primary` or `secondary`; `label` and `color` are optional.

If a package declares no views, the API supplies `metric_grid` for a `metric_set` dataset and `table` for every other profile.

### Package manifest

A table output continues to point at a CSV file. The structured declaration is attached to that output:

```json
{
  "role": "hourly_flow",
  "kind": "table",
  "title": "Hourly cyclist flow",
  "path": "results/hourly_flow.csv",
  "profile": "timeseries",
  "fields": [
    {"key": "time", "label": "Time", "type": "datetime", "semantic": "time"},
    {"key": "cyclists", "label": "Cyclists", "type": "number", "semantic": "measure", "unit": "cyclists/h"}
  ],
  "views": [
    {"type": "line_chart", "version": 1, "x": "time", "series": [{"field": "cyclists"}]},
    {"type": "table", "version": 1}
  ]
}
```

The importer stores `profile`, `fields`, and `views` in the output metadata, normalizes the CSV rows into the dataset contract, and rejects incompatible schemas or views before publishing.


### Structured simulation output

The run and comparison detail endpoints return:

```json
{
  "id": "output-uuid",
  "role": "hourly_flow",
  "kind": "table",
  "title": "Hourly cyclist flow",
  "display_order": 3,
  "data": {"schema_version": 1, "profile": "timeseries", "fields": [], "columns": [], "rows": []},
  "views": [{"type": "line_chart", "version": 1, "x": "time", "series": [{"field": "cyclists"}]}]
}
```

### Stored Editor.js block

Only the stable presentation UUID is stored in `GeoStory.content`:

```json
{
  "type": "simulationResult",
  "data": {"presentation_id": "presentation-uuid"}
}
```

Saving a story rejects duplicate blocks and presentation IDs belonging to another story.

### Expanded story-detail block

The story detail endpoint preserves `presentation_id` and adds a read-only expansion:

```json
{
  "type": "simulationResult",
  "data": {
    "presentation_id": "presentation-uuid",
    "presentation": {
      "id": "presentation-uuid",
      "caption": "Morning demand",
      "view": {"type": "line_chart", "version": 1, "x": "time", "series": [{"field": "cyclists"}]},
      "source": {
        "type": "run",
        "id": "run-uuid",
        "title": "1,000 cyclists to Hamburg Hbf",
        "model": {"id": "model-uuid", "title": "Cycling model"}
      },
      "output": {"id": "output-uuid", "role": "hourly_flow", "kind": "table", "title": "Hourly cyclist flow", "display_order": 3, "data": {}, "views": []}
    }
  }
}
```

`presentation` is `null` if its output is no longer publicly visible, so no private data is exposed.

### Presentations

A `GeoStoryResultPresentation` has:

- `story`: the owning GeoStory, deleted with the story;
- `output`: the exact simulation output, protected from deletion while referenced;
- `caption`: optional story-specific caption for the table, chart or metric grid;
- `view_type`: table, metric grid, bar chart or line chart;
- `configuration`: the type-specific v1 properties other than `type` and `version`.

Only a `kind: "table"` output of a published run or comparison whose model is also published can be selected. Replacing a package must first remove or migrate the presentations that depend on its outputs.

The public field is `caption`, not `title`. In the expanded block, `caption` falls back to the output title when the presentation has none.

Image outputs have no result block. A story shows an image with the Editor.js `image` block.

## Errors

Errors use the DRF default body.

| Where | When | Response |
| --- | --- | --- |
| Package import | A dataset schema or view is incompatible with the declared fields, or a field reference is unknown. | The import is rejected before publishing, with the list of problems. |
| Saving a story | A `simulationResult` block is duplicated, or its `presentation_id` belongs to another story. | `400` with the problem under `content`. |
| Reading a story | The presentation's output is no longer publicly visible. | `200`; the block's `presentation` is `null`. |

## Related

- [GeoStories API](geostories.md)
- [GeoSimulations API](geosimulations.md)
- [Content architecture](../architecture/content.md)
- [GeoSimulations architecture](../architecture/geosimulations.md)
- [Glossary](../../GLOSSARY.md)
