# Tech stack

The TOSCA backend is a Django REST API with the Django admin. It manages geodata engines and their layers (publishing them through GeoServer), serves a layer catalog, and stores content such as campaigns, events, feedback, stories and simulations. Users sign in through Keycloak, spatial data lives in PostGIS, and uploaded media goes to S3-compatible object storage.

## Building blocks

### Components

| Component | Technology and version | Role in TOSCA |
| --- | --- | --- |
| Language and runtime | Python, `requires-python >=3.14`; container image `python:3.14-slim` | Runs the API and workers. |
| Package manager | uv (version not pinned); `geoserver-rest` is a git submodule in `vendor/geoserver-rest` | Installs and locks dependencies (`uv sync`, `uv run`). |
| Web framework | Django `>=5.2.16,<5.3`, with GeoDjango (GDAL, GEOS, PROJ in the image) | Models, admin, migrations, spatial fields. |
| API layer | Django REST Framework `>=3.15.0`, djangorestframework-gis `>=1.2.0`, dj-rest-auth `>=7.0.1` | REST endpoints, GeoJSON serializers, pagination, throttling. |
| WSGI server and static files | gunicorn `>=22.0.0` (production), Django `runserver` (development), WhiteNoise `>=6.7.0` | Serves the API; WhiteNoise serves collected static files. |
| Database | PostgreSQL 16 with PostGIS 3.4 (`postgis/postgis:16-3.4`), driver psycopg 3 `>=3.2.0` | Stores all application data and spatial data; also read by GeoServer. |
| Map server | GeoServer 2.28.5 (`GEOSERVER_VERSION` in the env templates), image `ghcr.io/digitalcityscience/tosca-geoserver`; client `geoserver-rest` (not pinned) | Publishes layers over OGC services; Django configures it through its REST API. |
| Identity provider and auth | Keycloak (external, not in the compose files; version not pinned), python-keycloak `>=4.0.0`, PyJWT `>=2.13.0`, django-allauth `==65.14.1` | Login and bearer-token (JWT) validation against the realm's JWKS; roles synced from Keycloak. DRF token and session auth are also enabled. |
| Object storage | S3 API through django-storages `>=1.14.6` and boto3 `>=1.42.0`; Garage `dxflrs/garage:v2.3.0` in development | Media files. Production points at any S3-compatible service via `S3_*` variables. |
| Task queue (optional) | Celery `>=5.5.0` and Redis `redis:7-alpine` (`celery` extra) | Background simulation jobs; see "Optional parts". |
| API schema and docs | drf-spectacular `>=0.29.0` | Generates the OpenAPI schema for Swagger documentation. |
| Testing | pytest `>=9.0.3`, pytest-django `>=4.8.0`; `integration` marker for tests that need live GeoServer | Unit and integration tests (`make test`, `make test-integration`). |
| Linting and hooks | ruff (line length 100), pre-commit `>=4.0.0`; mypy `>=1.11.0` is listed in the `dev` extra | Style checks and commit hooks; GitHub Actions runs ruff and pytest. |
| Containers | Docker Compose (`docker-compose-dev.yml`, `docker-compose-prod.yml`), nginx `1.27-alpine` | Runs the containers; production adds a public nginx proxy and an nginx container for the web app. |
| Other libraries | nh3, django-cryptography, SQLAlchemy `>=2.0`, Pillow, jsonschema | HTML sanitizing, encrypted fields, inspecting external PostGIS databases, images, schema validation. |

### Django apps

All apps live under `tosca_api/apps/`.

| App | Responsibility |
| --- | --- |
| `authentication` | Keycloak token authentication, role registry and role sync, identity helpers. |
| `campaigns` | Campaign records. |
| `catalog_api` | Read-only v1 API for engines, layers, layer groups, styles and sprites. |
| `core` | Shared base model, media assets and image handling, pagination, permissions, task-backend switch. |
| `events` | Events, event series, event types and taxonomy terms. |
| `external_catalog` | External services and categories harvested from remote catalogs, with visibility rules. |
| `featurelinks` | Feature links (one `FeatureLink` model), exposed in GeoStory and event detail. |
| `feedback` | GeoFeedback forms, feedback layers and submissions. |
| `footer` | Footer content, logos and documents. |
| `geocontext` | Rich content editor (admin verbose name) with content preflight commands. |
| `geodata_providers` | Geodata engines (the app name keeps the older term), workspaces, stores and layers; syncs them to GeoServer and PostGIS. |
| `geosimulations` | Simulation models, data bindings, runs, packages and result delivery. |
| `geostories` | GeoStories with scenes and simulation result presentations. |
| `ogcapi` | OGC API - Processes facade over simulations, Keycloak bearer tokens only. |
| `organizations` | Organizations, app entitlements, user authorization snapshots. |
| `tosca_web` | Installed app with the models `Layer` and `ParticipationForm`, with serializers, views and a `urls.py` for `layers/` and `participation/`. `tosca_api/urls.py` does not include that `urls.py` and the app has no migrations, so it serves no endpoint. |

## How it works

### How the components talk to each other

```mermaid
flowchart LR
    Browser["Browser / web app"] -->|HTTP| Nginx["nginx (prod)"]
    Nginx -->|API, admin| Django["Django API"]
    Nginx -->|web app, media| Web["web app (nginx)"]
    Browser -->|OIDC login, JWT| KC["Keycloak (external)"]
    Django -->|validate JWT via JWKS| KC
    Django -->|SQL| DB[("PostgreSQL / PostGIS")]
    Django -->|REST admin API| GS["GeoServer"]
    GS -->|JDBC| DB
    Django -->|S3 API| S3[("S3 storage / Garage")]
    Django -.->|optional broker, cache| Redis[("Redis")]
    Celery["celery worker and beat"] -.-> Redis
    Celery -.-> DB
```

In development there is no nginx or `web` container; the browser talks to Django on port 8000 and to Garage directly for presigned media URLs. In production, Django also writes media to a shared volume that the nginx containers serve read-only when the filesystem backend is used; the production compose file sets `DJANGO_STORAGE_BACKEND: s3`. Keycloak is configured with `KEYCLOAK_*` variables and runs outside the compose files of this repository and of the TOSCA platform.

## Configuration

### Optional parts

| Part | Default | Switch |
| --- | --- | --- |
| Celery and Redis task backend | Off: queue in Postgres, run by the `run_simulation_worker` command | `TOSCA_TASK_BACKEND=celery` and `REDIS_URL`; install the `celery` extra (production build arg `UV_EXTRAS="--extra celery"`); start the compose profile `celery` (redis, celery-worker, celery-beat). |
| Redis cache | Off: cache is a database table | Setting `REDIS_URL`. |
| User-started simulation runs | Off | `GEOSIMULATIONS_RUNS_ENABLED=true`; needs a simulation runner and the worker (compose profile `simulation-runs` for `geosim-worker` in development). |
| OGC API - Processes | Off (answers 404) | `GEOSIMULATIONS_OGC_API_ENABLED=true`. |
| S3 media storage | Setting default is `filesystem`; both compose files set `s3` | `DJANGO_STORAGE_BACKEND=filesystem` or `s3`. |

Environment values come from `.env.development` or `.env.production`, created from the `.example` templates (see `README.md`).

## Related

- [Architecture overview](overview.md)
- [GeoSimulations setup](../guides/geosimulations-setup.md)
- [Backend image and start-up](../guides/deployment.md)
- [Glossary](../../GLOSSARY.md)
