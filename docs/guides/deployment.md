# Backend image and start-up

What the TOSCA backend contributes to an installation: how its image is built and published, what the container needs at start, and how you check that it is healthy.

Installing, running and updating the platform is documented in the [TOSCA repository](https://github.com/digitalcityscience/TOSCA). It pulls this image, passes the settings, and runs the database migrations and storage set-up. This page is for operators who run the backend container themselves and for people who debug it inside an installation.

## Before you start

- Docker, to build or run the image.
- For a local build, the `vendor/geoserver-rest` submodule: run `git submodule update --init --recursive` first.
- A PostgreSQL/PostGIS database, GeoServer, S3-compatible object storage and a Keycloak realm. The container refuses to start without them (see "Required settings").

## Build and publish the image

Build the production image from this checkout:

```bash
make image IMAGE=tosca-backend:dev
```

`make image` uses `docker/django/Dockerfile.prod` with the same build arguments as CI. The build installs the locked production dependencies, including `vendor/geoserver-rest`, and sets the version and commit that `/api/version` reports. To include Celery and Redis support, build with `docker build -f docker/django/Dockerfile.prod --build-arg UV_EXTRAS="--extra celery" .` instead; `make image` does not pass that argument.

Two workflows run on GitHub. Neither deploys anything to a server.

| Workflow | Runs on | Does |
|---|---|---|
| [ci.yml](../../.github/workflows/ci.yml) | pull requests, pushes to `main`, manual dispatch | Scans commits for secrets, builds the production image for `linux/amd64`, runs ruff and pytest against PostGIS and Garage, smoke-tests the image in production mode. Pushes nothing. |
| [release.yml](../../.github/workflows/release.yml) | a `v*` tag, manual dispatch with an existing tag | Checks the tag, builds `linux/amd64` and `linux/arm64` once, tests the amd64 image from that build, pushes it as `ghcr.io/digitalcityscience/tosca-backend:<version>` and creates the GitHub Release. |

There are no `latest` or `main` image tags, and a published version is never replaced. The release steps are in [Releases](../development/releases.md). A platform release pins the published image in the TOSCA repository.

## Required settings

At start, the entrypoint runs `manage.py check --deploy`. The container exits when a check reports an error. Besides Django's own deploy checks, [tosca_api/apps/core/checks.py](../../tosca_api/apps/core/checks.py) adds these errors:

| Id | Fails when |
|---|---|
| `tosca.settings.E001` | `DJANGO_SECRET_KEY` is unset or the development default. |
| `tosca.settings.E002`, `E003` | `FIELD_ENCRYPTION_KEY` is unset or not a valid Fernet key. |
| `tosca.settings.E004`, `E005` | `KEYCLOAK_ISSUER` or `KEYCLOAK_JWKS_URL` is empty. |
| `tosca.settings.E006` | `KEYCLOAK_CLIENT_ID` is empty or the development default. |
| `tosca.settings.E007` | `GEOSERVER_ADMIN_PASSWORD` is the development default. |
| `tosca.settings.E008`, `E009` | `STATIC_ROOT` or `MEDIA_ROOT` is not configured. |
| `tosca.settings.E010` | A media storage alias does not use S3. Set `DJANGO_STORAGE_BACKEND=s3` and the three bucket names. |
| `tosca.settings.E020` to `E023` | `TOSCA_TASK_BACKEND` is unknown, or `celery` or `REDIS_URL` is set without the Celery and Redis packages or the broker address. |

Keycloak is therefore required: a container without a realm does not start. `DJANGO_ALLOWED_HOSTS` must list every host name that reaches the container, including the one the health check uses (`DJANGO_HEALTHCHECK_HOST`). The full variable list is in `.env.production.example`; see also [Setup and configuration](setup-and-configuration.md).

## Start-up behavior

The entrypoint is [docker/django/entrypoint.prod.sh](../../docker/django/entrypoint.prod.sh). It runs as root only to fix volume ownership, then runs every step and the server as `appuser`. Each step has a switch:

| Variable | Default when unset | Effect |
|---|---|---|
| `RUN_UV_SYNC_ON_STARTUP` | `false` | Sync Python dependencies. |
| `RUN_MIGRATIONS_ON_STARTUP` | `false` | Run `migrate` and `createcachetable`. |
| `CONFIGURE_STORAGE_CORS_ON_STARTUP` | `false` | Run `configure_storage_cors`. |
| `RUN_COLLECTSTATIC_ON_STARTUP` | `true` | Run `collectstatic`. |
| `RUN_SETUP_DEFAULT_ENGINE` | `true` | Run `setup_default_engine`. |
| `RUN_DEFAULT_GEODATA_PROVIDER_SYNC_ON_STARTUP` | `true` | Run `sync_geoserver --default`. |

The settings check always runs. Set a switch to `false` when another step handles the work. A platform installation, for example, runs `migrate` and `init_storage` once as separate jobs and turns the two start-up switches off. After the steps, the entrypoint starts Gunicorn on port 8000. `GUNICORN_WORKERS`, `GUNICORN_THREADS` and `GUNICORN_TIMEOUT` are read by the Compose files, not by the image's default command.

## Static and media files

- Static files: `collectstatic` writes to `DJANGO_STATIC_ROOT`, and WhiteNoise serves them from the Django process under `DJANGO_STATIC_URL`.
- Media: production stores every media alias in S3-compatible object storage (check `E010`). Responses carry presigned URLs. See [Media storage](../architecture/media-storage.md).

## Check the result

The container exposes three endpoints. They answer only for a `Host` header listed in `DJANGO_ALLOWED_HOSTS`.

| Endpoint | Answers |
|---|---|
| `GET /healthz` | `200` while Django handles requests. Checks nothing else. |
| `GET /readyz` | `200` when the database connection works, otherwise `503`. |
| `GET /api/version` | `component`, `version`, `revision` and `platform_version`. The first three are set at image build time; `platform_version` comes from the `TOSCA_VERSION` variable that the installation passes. |

```bash
curl -fsS http://localhost:8000/readyz
curl -fsS http://localhost:8000/api/version
```

## The Compose file in this repository

`docker-compose-prod.yml` builds the backend image from this checkout and runs it with PostgreSQL/PostGIS, the published GeoServer image, a web app container and a public nginx proxy. Its `celery` profile adds Redis, a Celery worker and Celery beat. `make set-env ENV=prod` selects it together with `.env.production`. Use it to try the production image from a checkout. It does not read the component versions that a platform release pins, so use the TOSCA repository to install the platform.

## Related

- [Releases](../development/releases.md)
- [Setup and configuration](setup-and-configuration.md)
- [GeoSimulations setup](geosimulations-setup.md)
- [Media storage](../architecture/media-storage.md)
- [Configuration reference](configuration-reference.md)
- [Glossary](../../GLOSSARY.md)
