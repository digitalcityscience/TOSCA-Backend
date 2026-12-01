# GeoSimulations setup

How you switch on simulation runs, register runners and offer simulations to external clients.

Simulations run on external runners. TOSCA queues jobs, sends them, imports the result package and serves the outputs. Everything here is off by default.

## Before you start

- A running TOSCA backend and Django admin access with the right to change simulation models.
- A runner that speaks `tosca-v1` or `ogc-api-processes`.
- A way to run the job queue. Without Celery you start the `run_simulation_worker` command; with Celery you also need Redis.

The commands below use the Compose files of this repository (`docker-compose-dev.yml`, `docker-compose-prod.yml`).

> Note: a platform installation made from the [TOSCA repository](https://github.com/digitalcityscience/TOSCA) passes only `GEOSIMULATIONS_RUNS_ENABLED` and `GEOSIMULATIONS_ALLOW_ANONYMOUS_RUNS` to the backend, both `false` unless you set them in `.env.production`. It does not pass `GEOSIMULATIONS_CALLBACK_BASE_URL`, `GEOSIMULATIONS_OGC_API_ENABLED`, `GEOSIMULATIONS_OGC_API_ROLE`, `TOSCA_TASK_BACKEND` or `REDIS_URL`. Its `compose.yaml` defines no service that processes simulation jobs: no `run_simulation_worker` process, no Celery worker or beat, no Redis. The worker service `geosim-worker` is defined only in this repository's `docker-compose-dev.yml`, and the `redis`, `celery-worker` and `celery-beat` services only in this repository's Compose files, under the `celery` profile.

## Steps

### Switch on runs

Set these in `.env.development` or `.env.production`:

```dotenv
GEOSIMULATIONS_RUNS_ENABLED=true
# Only for tosca-v1 runners, which call back: a URL the runner can reach.
GEOSIMULATIONS_CALLBACK_BASE_URL=http://django:8000
```

Jobs need a worker. Without Celery, start the database-queue worker:

```bash
docker compose --env-file .env.development -f docker-compose-dev.yml \
  --profile simulation-runs up -d geosim-worker
```

`docker-compose-prod.yml` has no `geosim-worker` service. With that file, use the Celery profile below or run `manage.py run_simulation_worker` as your own process.

### Register a runner

1. In the Django admin, open **Simulation runners** and add the runner with its base URL, token and protocol.
2. Select the runner on a simulation model.
3. Run the **sync models** action.

| Protocol | The runner offers | Result transfer |
|---|---|---|
| `tosca-v1` | `GET /models`, `POST /jobs`, calls TOSCA back | Runner uploads to a presigned URL |
| `ogc-api-processes` | OGC API - Processes (Part 1: Core 1.0), asynchronous | Push (runner uploads) or pull (TOSCA downloads) |

For OGC runners TOSCA polls the job status, so TOSCA needs no inbound endpoint for them.

### Use the simulation profile

An OGC process can describe itself to TOSCA beyond the standard, in two optional extension members. A process that omits them still works.

- `x-ui` in an input's schema declares widget, group and unit for the run form. Map inputs use the OGC formats `geojson-geometry`, `geojson-feature-collection` and `ogc-bbox`. `feature-select` and `feature-edits` let users pick or edit features of a reference layer. Edits are sent as a change set (removed, changed and new features), at most 500 per run, inside an edit area.
- `x-tosca` on the process declares the expected outputs, the reference layers the user may edit, and the data needs: the data the process requires, who may provide it (the runner, TOSCA, or either), the coordinate systems and formats it accepts, and a size limit.

When TOSCA provides the data, bind a PostGIS layer to the data need on the simulation model's admin page: id column, attribute map and optional value maps. Before a job is sent, a worker exports the layer, selected by the study area, with attributes mapped and the user's edits applied, and gives the runner an expiring link. A model that is visible beyond its organization can bind only a public, published layer, and the layer's store must hold its own database credentials.

The contract is specified in [simulation profile 1](../api/geosimulations-profile.md) and the [data needs addendum](../api/geosimulations-data-needs.md).

### Offer simulations through OGC API - Processes

TOSCA also serves its simulations as an OGC API - Processes endpoint at `/api/v1/ogcapi/`. It applies the same rules as the web app API: run access, quotas, run reuse and the job queue.

```dotenv
GEOSIMULATIONS_OGC_API_ENABLED=true
# Keycloak realm role a caller needs, on top of the model's run access.
GEOSIMULATIONS_OGC_API_ROLE=simulation-api
```

Callers authenticate with a Keycloak Bearer token. Anonymous access is never allowed there. The code is in `tosca_api/apps/ogcapi/`.

### Optional: use Celery and Redis

The default setup needs neither. Set `TOSCA_TASK_BACKEND=celery` to run background work on Celery with Redis as broker and cache:

```dotenv
TOSCA_TASK_BACKEND=celery
REDIS_PASSWORD=<long-random-value>
REDIS_URL=redis://:<same-value>@redis:6379/0
CELERY_WORKER_CONCURRENCY=2
```

```bash
docker compose --env-file .env.development -f docker-compose-dev.yml --profile celery up -d
```

This starts `redis`, `celery-worker` and one `celery-beat`. Do not run `geosim-worker` as well. A production image needs the optional dependencies: build it with `UV_EXTRAS="--extra celery"` (see [Backend image and start-up](deployment.md)).

| Feature | With Celery and Redis | Without |
|---|---|---|
| Simulation job queue, status polling | Beat task every few seconds | `geosim-worker` loop |
| Several jobs at once | Worker concurrency | Start more than one worker |
| Stale-job check, retention purge | Beat | Worker loop, or `purge_simulation_runs` from cron |
| Catalog harvest and health check | Celery tasks | Threads in the Django process (lost on restart) |
| Shared cache, request throttles | Redis | Database table `tosca_cache` |

The job queue itself always lives in PostgreSQL, so losing Redis loses no job.

## Check the result

Check a runner before you register it:

```bash
docker compose --env-file .env.development -f docker-compose-dev.yml exec django \
  uv run python manage.py validate_simulation_contract \
  --process http://runner:8080/processes/<process-id>
```

The command lists every profile problem and exits with code 1 if it finds one. After you start a run, its `execution_state` moves from `queued` to `running` and then to `succeeded` or `failed`; if it stays `queued`, no worker is processing jobs.

## Related

- [GeoSimulations architecture](../architecture/geosimulations.md)
- [GeoSimulations API](../api/geosimulations.md)
- [Backend image and start-up](deployment.md)
- [Glossary](../../GLOSSARY.md)
