# Simulation profile 1: data needs

An addendum to [Simulation profile 1](geosimulations-profile.md): how a process declares the data it needs, and how TOSCA delivers it to the runner.

Everything here is optional and additive. A process without `dataNeeds` behaves as the profile describes.

## Principles

1. **Ownership is per data need.** For each piece of data a process declares who may provide it: the runner, TOSCA, or either.
2. **By reference.** TOSCA never puts data into the execute request. It sends an expiring link the runner pulls (a standard OGC input by reference).
3. **Study area is not the edit area.** The study area is what gets simulated and what TOSCA clips data to. An edit area only bounds where the user may edit, and lies inside the study area.
4. **TOSCA applies edits to data it owns.** The runner receives the already edited, clipped copy. For runner-owned data the change set of the profile stays.

## Declaration

```json
"x-tosca": {
  "dataNeeds": [
    { "id": "network", "title": "Cycling network", "kind": "vector",
      "providers": ["runner", "tosca"],
      "input": "network_data",
      "geometryType": "LineString",
      "idProperty": "gml_id",
      "properties": { "type": "object", "required": ["oberflaeche", "infrastructure_type"],
                      "properties": { "oberflaeche": { "type": "string", "enum": ["Asphalt", "Kopfsteinpflaster"] },
                                      "infrastructure_type": { "type": "string" } } },
      "bufferM": 0 }
  ]
}
```

| Key | Meaning |
|---|---|
| `id` | Name of the need. If a `referenceLayers` entry has the same id, both describe the same data: when TOSCA provides it, TOSCA also supplies that reference layer to the web app. |
| `kind` | `vector` now. `raster` (terrain, cloud-optimised GeoTIFF) and `3d` (CityJSON from 3DCityDB) are reserved; declaring them is valid, but TOSCA cannot bind them. |
| `providers` | `["runner"]`, `["tosca"]` or both. With both, staff choose per model in the Django admin. |
| `input` | Name of the process input that receives the link. It must be a string input with `contentMediaType`. The web app never shows it. |
| `geometryType`, `idProperty`, `properties` | What the data must look like: geometry type, the id attribute, and the required attributes as JSON Schema (same restricted subset as `editable.properties`). |
| `bufferM` | Meters added around the study area when clipping (default 0, at most 10000). |

**Study area:** an input with `x-ui.role: "study-area"` (`format: ogc-bbox` or a polygon `geojson-geometry`), optionally `x-ui.maxAreaKm2`. At most one per process. Without one, TOSCA sends the whole layer.

## Binding

For a need TOSCA may provide, staff bind one TOSCA layer (PostGIS) to it on the model in the Django admin: the layer, the id column, a column for each required attribute, and for attributes with `enum` a value map (layer value → allowed value; unmapped values are an error unless a default is set).

TOSCA checks a binding when it is saved: geometry type, columns exist, types fit, the id column is unique and not null, every layer value of a mapped enumeration is covered. A model whose process requires TOSCA (`providers: ["tosca"]`) cannot start runs while a binding is missing or invalid. With `["runner", "tosca"]` and no binding, the runner's own data is used and nothing is sent.

Saving a valid binding also builds the reference layer the web app shows (the same hidden reference run as in simulation profile 1, built from the bound layer with the mapped attribute names and values).

## At run start

1. **Validate:** study area present when the process declares one as required, no larger than `maxAreaKm2`; every edit area inside the study area.
2. **Export** (in the worker, before dispatch): the bound layer, attributes renamed and values mapped, clipped to study area plus `bufferM`, reprojected to CRS84 (or as set under [Delivery options](#delivery-options)), with the change set of an edited need applied (deleted removed, updated attributes overridden, created appended with generated ids). Format: GeoPackage by default, one layer named after the need id.
3. **Limits:** export size at most `GEOSIMULATIONS_DATA_EXPORT_MAX_BYTES` (default 2 GB); a larger export fails the job with a clear message.
4. **Send:** the file goes to TOSCA storage; the process input named by `input` gets `{"href": "<expiring link>", "type": "application/geopackage+sqlite3"}`. The link lives as long as the runner's timeout. The `network_edits`-style input of that need is NOT sent, because the edits are already in the data.
5. **Record:** the export's SHA-256 and size are stored on the run.

**Reuse:** a finished run is reused only when the binding and the bound layer are unchanged since it ran (their `updated_at`), on top of the existing rules. Changes made to the table outside TOSCA are not detected; the Django admin has a "data changed" action on the binding that invalidates reuse and rebuilds the reference layer.

**Cleanup:** export files are removed when the job ends, and by the existing retention purge after `upload_days` at the latest.

## Security

- The link is presigned, single-object, read-only and expires; it is the only credential the runner gets. No database or GeoServer access.
- Column names come from the binding saved in the Django admin and are validated against the layer's real columns; they are never taken from the process or the user. All SQL uses identifiers quoted by the database driver and values as parameters.
- The export runs with a statement timeout and the size cap.
- A change set is validated exactly as in simulation profile 1 before it is applied.

## Binding and export rules

- **Who may bind what:** the model's organization must be able to read the layer. A model visible beyond its organization may only bind a public and published layer, because the bound layer is also shown as the reference layer. Both rules are checked when a binding is saved, on every re-check and at every export; a binding that fails them becomes invalid and its reference layer is dropped.
- **Credentials:** the export always connects with the bound layer's store credentials, read-only. A store without usable credentials makes the binding invalid.
- **Layer shape:** one coordinate system (not 0) for all geometries. Features without geometry are left out of the export.
- **Value maps are optional:** a layer value that is already an allowed value needs no mapping.
- **Defaults:** a need attribute may declare `default`. TOSCA fills defaults into features the user creates. A required attribute of a need whose reference layer allows `create` must be editable or have a default, or the sync fails.
- **Ids:** the id attribute can never be set or changed through a change set. Ids of created features are generated per job.
- **Clipping keeps features whole:** every feature that touches the study area plus buffer is sent uncut.
- **Study area:** without `x-ui.maxAreaKm2` the cap is 100 km².
- **Export step:** it runs in the worker before the job is sent, outside the runner lock, under one time budget of half the worker's lock timeout; a finished export is reused when the runner is busy.

## Delivery options

Three optional keys on a data need say how the process wants its data delivered. In each list the first entry is the preferred one, as in the OGC convention for alternatives.

```json
{ "id": "network", "kind": "vector", "...": "...",
  "crs": ["http://www.opengis.net/def/crs/EPSG/0/25832", "http://www.opengis.net/def/crs/OGC/1.3/CRS84"],
  "formats": ["application/geopackage+sqlite3", "application/geo+json"],
  "maxBytes": 524288000 }
```

| Key | Meaning | Default |
|---|---|---|
| `crs` | Coordinate systems the process accepts, as OGC CRS URIs (`…/def/crs/EPSG/0/<code>` or `…/def/crs/OGC/1.3/CRS84`). TOSCA delivers in the bound layer's own system when it is listed (no reprojection), otherwise in the first. | CRS84 only |
| `formats` | Media types the process accepts. TOSCA delivers the first one it can produce and names it in the link's `type`. For `vector` TOSCA produces `application/geopackage+sqlite3` and `application/geo+json`. | GeoPackage only |
| `maxBytes` | Largest file the process accepts. TOSCA fails the job before sending anything larger; its own cap still applies. | TOSCA's cap |

Rules:

- A need whose `formats` contains nothing TOSCA can produce for its `kind` cannot be bound; if TOSCA is its only provider the sync fails.
- An unknown or malformed CRS URI fails the sync. At bind time TOSCA checks that the database can transform the layer to the chosen system.
- The study area and change sets stay in CRS84 whatever the delivery system is: they come from the map. TOSCA transforms created features into the delivery system.
- These keys describe what TOSCA delivers. Data the runner ships itself is not affected.

## Not supported

`raster` and `3d` bindings; geometry edits of existing features; several study areas; versioned layers.

## Related

- [Simulation profile 1](geosimulations-profile.md)
- [GeoSimulations API](geosimulations.md)
- [GeoSimulations architecture](../architecture/geosimulations.md)
- [GeoSimulations setup](../guides/geosimulations-setup.md)
- [Glossary](../../GLOSSARY.md)
