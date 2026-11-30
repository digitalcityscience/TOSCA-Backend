# TOSCA simulation profile 1: input, output and UI contract

One contract between a simulation (an OGC API – Processes server), TOSCA and the TOSCA UI. A new simulation that stays inside this profile needs no new backend code and no new UI component.

## Principles

1. **OGC first.** The process description is the input contract. Inputs are JSON Schema; map inputs use the four OGC `format` values. Everything TOSCA adds is optional and lives under `x-ui` (per input) and `x-tosca` (per process). A process that ignores the profile still works with the existing form.
2. **One widget per input shape, one viewer per output kind.** Dispatch is by schema, never by model key or role.
3. **Additive.** The package manifest format stays version 1. Existing packages and `tosca-v1` runners keep working.

## 1. Inputs

An input's widget is chosen in this order: `x-ui.widget`, then `format`, then `enum`, then `type`.

| Widget | Chosen by | Value sent to the process |
|---|---|---|
| number, integer, text, date, select, switch | `type` / `enum` / `format: date` (exists today) | scalar |
| `date-time` | `format: date-time` | RFC 3339 string |
| `list` | `type: array` with scalar or `enum` items | array |
| `geometry` | `format: geojson-geometry` | GeoJSON geometry, CRS84 |
| `feature-collection` | `format: geojson-feature-collection` | GeoJSON FeatureCollection, CRS84 |
| `bbox` | `format: ogc-bbox` | `{"bbox": [w, s, e, n]}`, CRS84 |
| `feature-select` | `x-ui.widget` | array of feature ids of one reference layer |
| `feature-edits` | `x-ui.widget` | a change set (below) |

`x-ui` keys, all optional, inside an input's `schema`:

| Key | Meaning |
|---|---|
| `widget` | One of the widget names above |
| `group` | Label; inputs with the same group are shown together |
| `unit` | Unit shown next to the field (UCUM code, e.g. `km/h`, `min`) |
| `geometryTypes` | For `geometry` / `feature-collection`: allowed types, e.g. `["Polygon"]` |
| `layer` | For `feature-select` / `feature-edits`: id of a reference layer |
| `maxItems` | For `feature-select`: most features (default 100) |
| `maxEdits` | For `feature-edits`: most edits per run (default and hard cap 500) |
| `maxAreaKm2` | For `feature-edits`: largest edit area (default 4) |
| `minZoom` | For `feature-select` / `feature-edits`: zoom from which the tool is active (default 15) |

Field order is the order of the inputs in the process description (TOSCA stores it as `x-order`).

### Change set (`feature-edits`)

The user first draws the edit area; only features inside it can be selected, and new features must lie inside it.

```json
{
  "area": [9.98, 53.54, 10.00, 53.55],
  "deleted": ["DEHH_123"],
  "updated": [{ "id": "DEHH_789", "properties": { "oberflaeche": "Kopfsteinpflaster" } }],
  "created": [{ "type": "Feature",
                "geometry": { "type": "LineString", "coordinates": [[9.99, 53.545], [9.991, 53.546]] },
                "properties": { "oberflaeche": "Asphalt" } }]
}
```

- The value schema of `feature-select` and `feature-edits` is fixed by the profile; TOSCA sets it at sync whatever the process declares.
- No geometry edits of existing features in profile 1: remove and draw again.
- Graph operations are UI tools only: "remove node" = delete the segments ending there; "connect nodes" = a new line snapped to two existing endpoints.
- **TOSCA validates:** shape; `area` is a valid box no larger than `maxAreaKm2` and inside the model bounds when known; `deleted + updated + created` ≤ `maxEdits`; `updated[].properties` and `created[].properties` against the layer's `editable.properties` schema; created geometry type is the layer's and lies inside `area`.
- **The runner validates:** every id exists, and applies the edits before simulating. Unknown ids fail the job with a clear message.

## 2. Process-level declarations (`x-tosca`)

Optional member of the process description:

```json
"x-tosca": {
  "profile": 1,
  "outputs": [
    { "role": "bike_flow", "kind": "vector_layer", "title": "Cyclists per segment", "required": true }
  ],
  "referenceLayers": [
    { "id": "network", "title": "Cycling network", "idProperty": "gml_id", "geometryType": "LineString",
      "editable": { "create": true, "delete": true,
                    "properties": { "type": "object", "properties": {
                        "oberflaeche": { "type": "string", "title": "Surface", "enum": ["Asphalt", "Kopfsteinpflaster"] } } } } }
  ],
  "reference": { "href": "/reference/package", "version": "2026-11" }
}
```

- `outputs`: what a run will produce. After import, a missing `required` output fails the job.
- `referenceLayers`: data the user may select from or edit. `editable` absent = select only.
- `reference`: a normal simulation package (manifest v1, `kind: "run"`) whose `vector_layer` outputs have `role` = reference layer id and keep `idProperty` as a feature attribute. `href` is on the runner's origin. TOSCA downloads it at sync when `version` changed (same fetch rules as pull) and imports it as the model's hidden reference run.

## 3. Outputs

The package manifest stays as it is. Viewer per kind:

| `kind` | Viewer | State |
|---|---|---|
| `vector_layer` | map layer with `style_hint` style and legend | exists |
| `trips` | replay | exists |
| `table` | table, metric grid, bar and line chart (`views`) | exists |
| `image` | image viewer | contract exists, viewer to build |

Raster layers and documents are added as new kinds when a simulation needs them.

## 4. What TOSCA exposes

- **REST, model detail:** `parameter_schema` (inputs with `format` and `x-ui`, plus `x-order`), new `expected_outputs` (= `x-tosca.outputs`) and new `reference_layers`: each `x-tosca.referenceLayers` entry plus what the UI needs to draw it from the reference run (`tiles_url`, `source_layer`, `style`, `legend`, `bounds`).
- **OGC facade:** process descriptions carry the input schemas with `x-ui` and the `x-tosca` member.
- **Validator:** `manage.py validate_simulation_contract --process <url or file> [--package <zip>]` reports every profile problem; runner authors run it before registering.

## 5. Code structure

- New app `tosca_api/apps/ogcapi/`: `core` (landing page, conformance registry, exception bodies, links, paging, authentication, role gate, throttles) and `processes` (the facade, moved from `geosimulations/ogc_api.py` and `ogc_mapping.py`). Further OGC API parts register their conformance classes and landing links with `core`. URLs stay `/api/v1/ogcapi/...`.
- Profile code stays in `geosimulations`: `schemas/simulation-profile-1.schema.json` (the `x-ui` and `x-tosca` vocabulary and the change-set schema) and one module `profile.py` (read a process description into model fields; validate values).

## Out of scope

Geometry edits of existing features; file upload inputs; raster and document outputs; saved, named scenarios; schema.org or STAC metadata; JSON Forms.

## Related

- [Profile 1 addendum: data needs](geosimulations-simulation-data-needs.md): who provides the data a simulation needs, and how TOSCA delivers it.
