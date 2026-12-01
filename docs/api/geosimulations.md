# GeoSimulations API

The HTTP contract for GeoSimulations: simulation models, their runs and comparisons, and each run's outputs (map layers, an animated replay, tables and images).

Field-level reference: the `GeoSimulations` and `OGC API - Processes` sections of the API reference at `/api/v1/docs/` (Swagger UI) or `/api/v1/redoc/`. Every operation there states its access, parameters, responses and examples. For the job flow see [the simulation job flow](../visuals/simulation-job-flow.html); for the components see [GeoSimulations architecture](../architecture/geosimulations.md).

Curated runs and comparisons come from simulation packages that staff import in the Django admin or with `import_simulation_package`. Visitors and users can also start runs, when enabled.

## Authentication

Reads are open. Only the requests below write.

| Request | Who may call it |
| --- | --- |
| `GET` on models, runs and comparisons | Anyone. A Keycloak bearer token widens what is readable. Writes on these resources answer `405`. |
| `POST /api/v1/geosimulations/{model_id}/runs/` and `.../comparisons/` | Callers who pass the `CanStartRuns` check and the model's `run_access` (see Rules). Keycloak and DRF bearer tokens only, no session cookies. |
| `POST /api/v1/geosimulations/jobs/{job_id}/callback/` | A simulation runner, with the job's own callback token. |
| `/api/v1/ogcapi/...` | Keycloak bearer tokens that carry the role in `GEOSIMULATIONS_OGC_API_ROLE`. |

## Endpoints

| Method and path | Purpose |
| --- | --- |
| `GET /api/v1/geosimulations/` | Models, by title. |
| `GET /api/v1/geosimulations/{model_id}/` | Model detail with its readable runs and comparisons. |
| `GET /api/v1/geosimulations/runs/` | Runs, newest first. Filters `model`, `mine=true`. |
| `GET /api/v1/geosimulations/runs/{run_id}/` | Run detail with outputs and file URLs. |
| `GET /api/v1/geosimulations/comparisons/` | Comparisons, newest first. Filters `model`, `run` (either side). |
| `GET /api/v1/geosimulations/comparisons/{id}/` | Comparison detail: both runs, KPI changes, outputs. |
| `POST /api/v1/geosimulations/{model_id}/runs/` | Start a run. |
| `POST /api/v1/geosimulations/{model_id}/comparisons/` | Start two runs and their comparison. |
| `POST /api/v1/geosimulations/jobs/{job_id}/callback/` | Runner status report. |
| `GET /api/v1/ogcapi/`, `.../conformance`, `.../processes`, `.../processes/{process_id}`, `.../jobs`, `.../jobs/{job_id}`, `.../jobs/{job_id}/results` | OGC API - Processes reads. |
| `POST /api/v1/ogcapi/processes/{process_id}/execution` | OGC API - Processes execution. |

## Rules

### Who may read

Anything outside the caller's visibility answers `404`, never `403`. `status` (`draft`, `published`, `archived`) lets organization members tell drafts apart; drafts and archived items are readable by the model's organization and, for runs, by their creator. Platform-exempt roles see everything. Once published, the audience is the item's `visibility`:

| Item | Values |
| --- | --- |
| Model | `public` (anyone) or `organization` (members of its organization). |
| Run, comparison | `public` (anyone, even if the model is organization-only), `organization` (the model's organization), `private` (only the user who started it), `link` (anonymous runs: anyone with the id; never listed, opened by id). |

A comparison is readable only when it and both its runs are. `run_count` and the `runs` and `comparisons` of a model detail count only what the caller may read. `?mine=true` (or `1`) returns an empty list for anonymous callers.

### Lists and ordering

All lists use cursor pagination: `{"next": ..., "previous": ..., "results": [...]}`, 20 items per page, follow `next` and `previous` (the `cursor` parameter is opaque). Models are ordered by title, runs and comparisons newest first.

### Starting runs

Two checks apply to both start endpoints:

1. `GEOSIMULATIONS_RUNS_ENABLED` must be on, else both answer `404` and `runnable` is `false`. Imported runs are unaffected.
2. The caller must pass `CanStartRuns` (signed in, or anonymous while `GEOSIMULATIONS_ALLOW_ANONYMOUS_RUNS` is on) and the model's `run_access`:

| `run_access` | Who may start runs |
| --- | --- |
| `anyone` | Any signed-in user; anonymous visitors while `GEOSIMULATIONS_ALLOW_ANONYMOUS_RUNS` is on. |
| `signed_in` | Any signed-in user. |
| `organization` (default) | Members of the model's organization. |
| `editors` | Editors (`WRITER` or `ADMIN`) of the model's organization. |

An anonymous caller who is turned away gets `401` (signing in may help); a signed-in caller gets `403`. Platform-exempt callers may always start runs and are not limited by quotas. A model detail says what to expect: `runnable` (runs are enabled and the model has an active runner) and `can_run` (and the caller passes `run_access`). The input form comes from `parameter_schema` (JSON Schema, draft 2020-12) with `default_parameters`.

- `202` with `"reused": false` and `execution_state: "queued"` for a new run; `200` with `"reused": true` for an identical run the caller may already read (same resolved parameters, seed and model version, finished or in progress). Identical anonymous requests reuse each other's runs.
- Anonymous runs are `link` runs. `visibility` is `private` (default) or `organization`, and only members may choose `organization`.
- Retention: anonymous runs and private runs nobody published are deleted after 30 days, failed started runs after 7 (`GEOSIMULATIONS_RETENTION_PRIVATE_DAYS`, `GEOSIMULATIONS_RETENTION_FAILED_DAYS`).

`execution_state` of a run or comparison: `imported` (curated), or for started items `queued`, `running`, then `succeeded` (outputs are there) or `failed`. `execution` (`message`, `error`, `started_at`, `finished_at`) is set only for the user who started it, exempt staff and anyone holding a `link` item's id.

### Quotas

Quotas count queued and running ("active") runs and runs started in the last 24 hours ("daily"). They apply to new runs only, not reused ones. A comparison starts two runs and both count.

| Scope | Settings (`GEOSIMULATIONS_QUOTA_` + suffix) |
| --- | --- |
| Signed-in user | `USER_ACTIVE`, `USER_DAILY` |
| Organization | `ORG_ACTIVE`, `ORG_DAILY` |
| Anonymous, per client address | `ANONYMOUS_ACTIVE`, `ANONYMOUS_DAILY` |
| All anonymous visitors together | `ALL_ANONYMOUS_ACTIVE`, `ALL_ANONYMOUS_DAILY` |

### Starting comparisons

One request starts both runs with the same seed, so the same agents run in both, and a comparison the runner computes once both finish. Rules are those of starting runs (per-side parameter validation, `link` comparisons for anonymous callers, quotas for both runs, the same status codes); `title` is at most 240 characters and the two sides must differ. Each run is reused when an identical readable run exists; when both are, an existing comparison of the pair is returned. Follow it until `execution_state` is `succeeded` or `failed`; while `queued`, the states of `baseline` and `candidate` show the step. `kpi_changes` are computed by TOSCA from both runs' `kpis` (`delta = candidate - baseline`, `delta_percent` is `null` for a baseline of 0). Comparisons have no `trips` output, and only changed features are in a difference layer.

### Runner callback

A runner with protocol `tosca-v1` receives each job as `POST {base_url}/jobs`:

```json
{
  "job_id": "<uuid>", "kind": "run", "model": { "key": "hamburg-bike-abm" },
  "run": { "key": "...", "title": "..." }, "parameters": { }, "seed": 7,
  "upload": { "url": "<presigned URL>", "method": "PUT", "headers": { }, "expires_at": "..." },
  "callback": { "url": "https://<callback-base>/api/v1/geosimulations/jobs/<job_id>/callback/", "token": "<token>" }
}
```

For a comparison, `kind` is `comparison`, `comparison` is `{key, title}`, and `baseline` and `candidate` each carry `{run_key, parameters, seed}`. The runner uploads the result package to `upload`, then reports `{"state": "running" | "succeeded" | "failed", "message"?, "error"?}` to the callback URL with `Authorization: Bearer <callback token>`.

- The callback URL is built from `GEOSIMULATIONS_CALLBACK_BASE_URL`; its host is accepted in addition to `ALLOWED_HOSTS`.
- `202` with `{"job_id", "state"}`. An unknown job and a wrong token both answer `404`, as does a job of an OGC runner (protocol `ogc-api-processes`): those jobs are polled and never call back. Late or repeated reports do not move a job that has gone on. `succeeded` without an uploaded package fails the job.

### Outputs

`outputs` are ordered by `display_order`. `role` is stable per model (for example `bike_flow`, `replay`, `kpis`); new models bring new roles, so identify an output by `kind`.

| `kind` | What the client receives |
| --- | --- |
| `vector_layer` | A map layer: presigned PMTiles `url`, `source_layer`, zoom range, `bounds`, MapLibre `style` and a `legend`. |
| `trips` | The animated replay: a gzip JSON file at `url`, with `size`, `sha256` and `metadata`. |
| `table` | The dataset inline in `data` (`schema_version`, `profile`, `fields`, `columns`, `rows`) and suggested `views`; at most 5,000 rows. Specified in [Simulation results in GeoStories](geostories-simulation-results.md). |
| `image` | A presigned `url` and `mime`. |

Categorical values in tiles, popups and legends translate through the item's `labels` (`{attribute: {value: {en, de}}}`). A model with a boolean `construction` parameter supports comparing runs with and without construction; its runs and comparisons have a `construction_sites` point layer whose categorical `effect` is `avoided` (cyclists who know about construction route around it) or `not_on_network` (no effect).

### File URLs

- Every `url` is a presigned storage URL issued after Django checked visibility, including for published runs: the buckets are not anonymously readable. Use it as is.
- URLs of one response share one expiry, `url_expires_at` (about one hour). When a request answers `403`, fetch the run detail again and retry with the fresh URL.
- Storage allows `fetch()` from the configured web app origins (`GET` and `HEAD`; `Content-Range`, `Accept-Ranges`, `ETag` and `Content-Encoding` exposed). Other installations run `make configure-storage-cors` with their `DJANGO_CORS_ALLOWED_ORIGINS`.
- Files are immutable and sent with `Cache-Control: private, max-age=3600`.

### OGC API - Processes

External clients run models through OGC API - Processes 1.0 under `/api/v1/ogcapi/`.

- Everything answers `404` while `GEOSIMULATIONS_OGC_API_ENABLED` is off (default). Only Keycloak bearer tokens with the role in `GEOSIMULATIONS_OGC_API_ROLE` get in; a platform-exempt role does not replace it, and callers are never exempt, so `run_access`, visibility and quotas apply as for the REST start endpoints.
- `process_id` is the model key; the job id is the run id. Execution is always asynchronous and answers `201` with a `Location` header, the job status and `reused`.
- Lists use `limit` (1 to 100, default 10) and `offset`. `GET /api/v1/ogcapi/jobs` lists the runs the caller started, filtered by `status`, `processID` and `type`.
- `GET .../results` takes `response=raw` (default: `204` with `Link` headers) or `document`, and returns expiring file links.
- Per-user throttles: `THROTTLE_OGC_EXECUTE` for execution, `THROTTLE_OGC_STATUS` for everything else.

## Errors

The REST endpoints use the DRF body `{"detail": "..."}`; validation errors are keyed by field (see [API getting started](getting-started.md#errors)).

| Status | When | Body |
| --- | --- | --- |
| `400` | Invalid `parameters`, another invalid field (such as a negative `seed`), or `visibility: organization` from outside the model's organization. | `{"parameters": ["agents: 9000 is greater than the maximum of 5000"]}`, `{"seed": ["..."]}` or `{"visibility": ["Only members of the model's organization can share runs with it."]}` |
| `401` | Anonymous caller who needs to sign in (`run_access`), or anonymous runs are off. | `{"detail": "Sign in to start runs of this simulation."}` with `WWW-Authenticate: Bearer realm="api"`. |
| `403` | Signed-in caller whom `run_access` does not allow. | `{"detail": "You are not allowed to start runs of this simulation."}` |
| `404` | Unknown id, an item outside the caller's visibility, or starting runs is off. | `{"detail": "Not found."}` or `{"detail": "Starting simulation runs is not enabled."}` |
| `405` | A write on a model, run or comparison resource. | `{"detail": "Method \"POST\" not allowed."}` |
| `409` | The model has no active runner (`runnable` is `false`). | `{"detail": "..."}` |
| `429` | A quota is reached. | `{"detail": "You: ..."}` with `Retry-After` in seconds. |

The `429` text starts with the subject: "You", "Your organization", "Runs from your connection" or "Anonymous visitors". An active-runs limit says to wait until one finishes and sets `Retry-After` to 60; a daily limit says so and sets `Retry-After` to the time until the oldest run leaves the 24-hour window. Callback errors are in Runner callback.

The OGC facade answers every error as an OGC exception document (RFC 7807 shaped):

```json
{ "type": "https://www.rfc-editor.org/rfc/rfc9110#section-15.5.5", "title": "No such process", "status": 404, "detail": "The process does not exist." }
```

`type` is a part-specific URI (no such process, no such job, result not ready) or the URI of the HTTP status; extra members such as `errors` (invalid inputs) may follow. Statuses: `400` bad body, paging, `status` or `response` value; `401` and `403` no valid token, missing role or `run_access` denies; `404` unknown process or job, facade off, runs off, or result not ready; `409` no active runner; `429` quota or throttle with `Retry-After`; `500` results requested for a failed job.

## Related

- [GeoSimulations architecture](../architecture/geosimulations.md)
- [GeoSimulations setup](../guides/geosimulations-setup.md)
- [Simulation job flow](../visuals/simulation-job-flow.html)
- [Simulation profile 1](geosimulations-profile.md)
- [Simulation profile 1: data needs](geosimulations-data-needs.md)
- [Simulation results in GeoStories](geostories-simulation-results.md)
- [GeoStories API](geostories.md)
- [Glossary](../../GLOSSARY.md)
