# GeoSimulations

GeoSimulations publishes simulation models, runs and their results. A run
enters TOSCA as a validated package, either imported by an admin or produced by
an external runner service that TOSCA calls. The results are map layers, a
replay, tables and images, stored in object storage and served through the API.
The `ogcapi` app also exposes models as OGC API Processes.

## Building blocks

Models, in `geosimulations/models.py`:

- `SimulationModel`: the catalog item. Holds status, visibility, `run_access`, a
  parameter schema, the runner and the profile data read from the runner.
- `SimulationRunner`: an external service (protocol `tosca-v1` or
  `ogc-api-processes`) with base URL, encrypted token, `max_concurrent_jobs`,
  `timeout_minutes`.
- `SimulationRun`: one execution with parameters, seed, `params_hash`, status,
  visibility and `execution_state` (imported, queued, running, succeeded, failed).
- `SimulationJob`: the queue entry for a started run or comparison, with its own
  state, attempts, lock and callback token hash.
- `SimulationOutput`: one result of kind `vector_layer`, `trips` (replay),
  `table` or `image`, with style, legend or table rows.
- `SimulationAsset`: a stored file (tiles, replay, image, package) with checksum.
- `SimulationComparison`: two runs of one model side by side, with its own outputs.
- `SimulationDataBinding`: binds a PostGIS layer to a data need of a process.

Services, in the same app:

- `jobs.py`: submission, quotas, dispatch, polling, callbacks, import, timeouts.
- `policy.py`: who may start and read runs (REST API and OGC API).
- `packages.py`, `importer.py`: validate a package, write its rows and files.
- `ogc_runner.py`, `profile.py`, `data_needs.py`: OGC runner client, simulation
  profile, data exports.
- `output_contracts.py`, `styles.py`, `tiles.py`: output formats, MapLibre styles
  and legends, PMTiles.
- `storage.py`, `delivery.py`, `lifecycle.py`, `retention.py`: object storage,
  expiring file links, buckets by status, purging old runs.
- `seed_bundles.py`: catalog seeds.

Management commands: `run_simulation_worker`, `start_simulation_run`,
`import_simulation_package`, `import_simulation_seed`, `export_simulation_seed`,
`sync_simulation_runners`, `validate_simulation_contract`,
`configure_storage_cors`, `purge_simulation_runs`.

Implementation map of the simulation profile and data needs, in
`tosca_api/apps/geosimulations/`:

| Piece | Where |
|---|---|
| Profile validation (`x-ui`, `x-tosca`) | `profile.py`, checked against `schemas/simulation-profile-1.schema.json` |
| Package manifest validation | `packages.py`, checked against `schemas/package-manifest-v1.schema.json` |
| Data needs: bindings, checks, export | `data_needs.py`, with `SimulationDataBinding` in `models.py` |
| Reading a process description into a model | `ogc_runner.py`, called by `sync_runner_models` in `jobs.py`; command `sync_simulation_runners` |
| Contract check for runner authors | `management/commands/validate_simulation_contract.py` |

## How it works

Interactive diagram: [Simulation job flow](../visuals/simulation-job-flow.html) (animated, with the API call behind each step).

### Life of a run

```mermaid
sequenceDiagram
    participant C as Caller
    participant A as TOSCA API
    participant Q as Job queue (Postgres)
    participant W as Worker
    participant R as Runner
    participant S as Object storage
    C->>A: POST start run
    A->>Q: create run (queued) and job (pending)
    W->>Q: claim job (SKIP LOCKED)
    W->>S: presigned upload URL
    W->>R: POST /jobs (parameters, upload URL, callback)
    R->>A: callback: running
    R->>S: PUT package.zip
    R->>A: callback: succeeded
    W->>Q: claim uploaded job
    W->>S: download package, import outputs and assets
    C->>A: GET run (poll): state, outputs, file links
```

1. The caller starts a run. `policy.py` checks that runs are enabled, that the
   model's `run_access` allows the caller and that the visibility is allowed.
2. `jobs.start_run` returns an identical readable run if one exists (same
   `params_hash`). Otherwise it checks the quotas and creates a queued run and a
   pending job. Anonymous runs get visibility `link`.
3. A worker claims the next due job with `SELECT ... FOR UPDATE SKIP LOCKED`. A
   lock older than `lock_timeout_seconds` is treated as abandoned.
4. Dispatch locks the runner row. If the runner already holds
   `max_concurrent_jobs` jobs, the job waits 30 seconds. An inactive runner fails
   the job.
5. TOSCA creates a presigned upload URL and posts the job to `{base_url}/jobs`
   with the runner token, the parameters, the seed, a callback URL and a one-time
   callback token. A failed dispatch is retried after 30 seconds, 2 minutes and
   10 minutes; the third failed attempt fails the job.
6. The runner reports `running`, uploads the zip to the URL and reports
   `succeeded` or `failed` at the callback endpoint, authenticated by the callback
   token. TOSCA checks that the package exists before the job becomes `uploaded`.
7. A worker imports the package: it validates the manifest and files, writes rows
   in one transaction, uploads the output files to storage, then removes the
   upload. The job and run become `succeeded`. Errors mark both `failed`.
8. A job at a runner longer than `timeout_minutes` is failed. Clients poll the
   run for `execution_state`; file URLs in responses expire.

A comparison has its own job; it waits until both runs have succeeded and only
`tosca-v1` runners compute it.

### Task backends

`TOSCA_TASK_BACKEND` selects the backend (`tosca_api/settings/base.py`,
`core/task_backend.py`). The job queue is always the `SimulationJob` table.

- `database` (default): no Redis. The command `run_simulation_worker` polls every
  `GEOSIMULATIONS_WORKER_POLL_SECONDS`, handles stale jobs, and applies retention
  hourly. Start it as the `geosim-worker` service of `docker-compose-dev.yml`. Catalog background
  work (harvest, health check) runs in threads of the web process.
- `celery`: Celery with Redis as broker. Beat runs `geosim.drain` at the poll
  interval and `geosim.purge` hourly (`geosimulations/tasks.py`). A drain handles
  jobs for up to 60 seconds. Tasks carry no job data. Needs `REDIS_URL` and the
  `celery` extra. Do not run `geosim-worker` as well.

### OGC API Processes

TOSCA as client: a runner with protocol `ogc-api-processes` is synced with
`sync_simulation_runners`, which reads each process description into the model
(parameter schema, outputs, data needs, transfer mode). Dispatch executes the
process; nothing calls back, so the worker polls the job status (5 to 60 seconds
apart) until `successful`, `failed` or `dismissed`. A job unknown for three
polls fails. In `push` mode the process receives a presigned upload target in
the reserved input `tosca_upload`; in `pull` mode TOSCA downloads the package
from the results. Every URL from a runner is checked: http(s) only, on the
runner origin or its `result_hosts`. The runner token goes to the origin only.
Responses and downloads have size and time limits.

TOSCA as server: `ogcapi/` serves the OGC API Processes Core 1.0 endpoints below
`/api/v1/ogcapi/` (landing, conformance, processes, execution, jobs, results).
The process id is the model key; the job id is the run id. Execution is
asynchronous and answers 201 with a job location. Results are expiring links,
`raw` or `?response=document`. Access: the feature must be enabled, the caller
needs a Keycloak bearer token with the role `GEOSIMULATIONS_OGC_API_ROLE`, and the
same `policy.py` rules, quotas and visibility apply as for the REST API.
Platform-exempt callers get no exemption. Requests are throttled per user.

### Simulation profile and data needs

A process declares `x-ui` per input and `x-tosca` per process (expected outputs,
reference layers, data needs); `profile.py` validates them. A data need is filled
from a PostGIS layer through `SimulationDataBinding`: before dispatch,
`data_needs.py` exports the layer as a clipped GeoPackage and the runner fetches
it through an expiring link. The contracts are in the pages linked below.

## Configuration

- Backend: `TOSCA_TASK_BACKEND`; Celery mode: `REDIS_URL`,
  `CELERY_TASK_TIME_LIMIT`, `CELERY_VISIBILITY_TIMEOUT`.
- Runs: `GEOSIMULATIONS_RUNS_ENABLED`, `GEOSIMULATIONS_ALLOW_ANONYMOUS_RUNS`,
  `GEOSIMULATIONS_CALLBACK_BASE_URL`, `GEOSIMULATIONS_QUOTA_*` (active and daily
  limits per scope).
- Worker: `GEOSIMULATIONS_WORKER_POLL_SECONDS`,
  `GEOSIMULATIONS_WORKER_LOCK_TIMEOUT_SECONDS`.
- Retention and data: `GEOSIMULATIONS_RETENTION_*`,
  `GEOSIMULATIONS_DATA_EXPORT_MAX_BYTES`.
- OGC API: `GEOSIMULATIONS_OGC_API_ENABLED`, `GEOSIMULATIONS_OGC_API_ROLE`,
  `THROTTLE_OGC_EXECUTE`, `THROTTLE_OGC_STATUS`.

## Related

- [GeoSimulations API](../api/geosimulations.md),
  [simulation profile](../api/geosimulations-profile.md),
  [data needs](../api/geosimulations-data-needs.md),
  [simulation results in GeoStories](../api/geostories-simulation-results.md)
- [GeoSimulations setup](../guides/geosimulations-setup.md)
- [Content: GeoStory scenes](content.md#geostories-and-scenes)
- [Glossary](../../GLOSSARY.md)
