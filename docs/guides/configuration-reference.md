# Configuration reference

Every environment variable the TOSCA backend and its own development stack understand, with the default and what it does.

This page does not show secret values. A secret has no default and you must set it for your installation.

## How configuration is loaded

Two environment files select the mode:

| `ENV` | File read | Settings module | Compose file |
|---|---|---|---|
| `dev` (default) | `.env.development` | `tosca_api.settings.development` | `docker-compose-dev.yml` |
| `prod` | `.env.production` | `tosca_api.settings.production` | `docker-compose-prod.yml` |

- The committed templates are `.env.development.example` and `.env.production.example`. They declare the same variables; only some values differ (see [Differences between the two templates](#differences-between-the-two-templates)). Create your file with `cp .env.<mode>.example .env.<mode>`.
- `tosca_api/settings/base.py` reads the file chosen by `ENV` if it exists. Otherwise the variables must already be in the process environment (Docker, CI). There is no `.env` fallback.
- Compose passes the whole file to the containers with `env_file`. Values written in a Compose `environment:` block win over the file; the tables name them where they matter.
- The settings module comes from `DJANGO_SETTINGS_MODULE`, which Compose builds as `tosca_api.settings.<ENV_TYPE>`. When unset, `manage.py` uses development, and `asgi.py` and the Celery app use production. Tests use `tosca_api.settings.test`.
- Logging, the external catalog and the presigned URL lifetime have no variables. Logging follows the mode: console in development, JSON on stdout and stderr in production. Presigned URLs last 3600 seconds and are fixed in code.

### Start-up checks

`python manage.py check --deploy` runs these checks. The production entrypoint runs it before the server starts and stops on any error.

| Check id | Refuses when | Variable |
|---|---|---|
| `tosca.settings.E001` | The secret key is empty or the insecure development placeholder. | `DJANGO_SECRET_KEY` |
| `tosca.settings.E002` | The key is not set. | `FIELD_ENCRYPTION_KEY` |
| `tosca.settings.E003` | The key is not a valid Fernet key. | `FIELD_ENCRYPTION_KEY` |
| `tosca.settings.E004` | The issuer is empty. | `KEYCLOAK_ISSUER` |
| `tosca.settings.E005` | The JWKS URL is empty. | `KEYCLOAK_JWKS_URL` |
| `tosca.settings.E006` | The client id is empty or still the development client id. | `KEYCLOAK_CLIENT_ID` |
| `tosca.settings.E007` | The password is still the development default. | `GEOSERVER_ADMIN_PASSWORD` |
| `tosca.settings.E008` | No static root. | `DJANGO_STATIC_ROOT` |
| `tosca.settings.E009` | No media root. | `DJANGO_MEDIA_ROOT` |
| `tosca.settings.E010` | A media storage alias does not use S3 (`default`, `media_public`, `media_archive`). | `DJANGO_STORAGE_BACKEND`, `S3_BUCKET_NAME`, `S3_PUBLIC_BUCKET_NAME`, `S3_ARCHIVE_BUCKET_NAME` |

Four more checks run on every management command, not only with `--deploy`:

| Check id | Refuses when | Variable |
|---|---|---|
| `tosca.settings.E020` | The task backend is not `database` or `celery`. | `TOSCA_TASK_BACKEND` |
| `tosca.settings.E021` | The task backend is `celery` and the `celery` package is missing. | `TOSCA_TASK_BACKEND` |
| `tosca.settings.E022` | The task backend is `celery` and no Redis URL is set. | `TOSCA_TASK_BACKEND`, `REDIS_URL` |
| `tosca.settings.E023` | A Redis URL is set and the `redis` package is missing. | `REDIS_URL` |

Settings also fail at import when `FIELD_ENCRYPTION_KEY`, `PG_HOST`, `PG_DOCKER_PORT`, `PG_DATABASE`, `PG_API_USER` or `PG_API_PASSWORD` is unset, when `DJANGO_STORAGE_BACKEND` is neither `filesystem` nor `s3`, and, with `s3`, when `S3_BUCKET_NAME` or `S3_PUBLIC_BUCKET_NAME` is empty.

### Reading the tables

- **Used by** is one of: Django settings, entrypoint, Compose (service name), build, tests.
- **Required** says whether the variable must be set. "No" means the default applies.
- **Default** is the code default. Where only a template or Compose gives a value, the cell says so. A cell that says "secret, no default" or "set per installation" holds no safe value.
- The GeoServer image is built outside this repository. For its variables, "Compose (geoserver)" means Compose hands the variable to that container; this page cannot confirm how the image reads each one, so those meanings follow the template comments.

## Django core and security

| Variable | Used by | Required | Default | Meaning |
|---|---|---|---|---|
| `ENV` | Django settings | No | `dev` | Mode: `dev` reads `.env.development`, `prod` reads `.env.production`. |
| `ENV_TYPE` | Compose (django) | Yes, in Compose | none | `development` or `production`; completes the settings module name. |
| `DJANGO_SECRET_KEY` | Django settings | Production | secret, no default | Django secret key; production fails to start without it; development falls back to a placeholder that check `E001` rejects. |
| `FIELD_ENCRYPTION_KEY` | Django settings | Yes | secret, no default | Fernet key that encrypts engine credentials in the database; changing it invalidates them. |
| `DJANGO_DEBUG` | Django settings | No | `False` | Read in base, but development forces `True` and production forces `False`; it has no effect in either mode. |
| `DJANGO_STATIC_URL` | Django settings | No | `/static/` | URL prefix of static files. |
| `DJANGO_STATIC_ROOT` | Django settings | No | `staticfiles` in the project root | Directory `collectstatic` writes to; Compose sets `/app/staticfiles`. |
| `DJANGO_MEDIA_URL` | Django settings | No | `/media/` | URL prefix of filesystem media; set an absolute URL when web and API are on different hosts. |
| `DJANGO_MEDIA_ROOT` | Django settings | No | `media` in the project root | Directory of filesystem media; Compose sets `/app/media`. |
| `TOSCA_VERSION` | Django settings | No | empty | Platform release shown as `platform_version` by `GET /api/version`. |

## Hosts, CORS and proxy

| Variable | Used by | Required | Default | Meaning |
|---|---|---|---|---|
| `DJANGO_ALLOWED_HOSTS` | Django settings | Production | `localhost,127.0.0.1` | Comma-separated host names the API answers to; development ignores it and allows local names. |
| `DJANGO_CORS_ALLOWED_ORIGINS` | Django settings | Production | empty; development: the local web app on port 5173 | Comma-separated origins allowed to call the API. |
| `DJANGO_CORS_ALLOW_CREDENTIALS` | Django settings | No | `true` | Send cookies and the `Authorization` header on cross-origin requests. |
| `DJANGO_HEALTHCHECK_HOST` | Compose (django) | No | `localhost` | Host header of the container health check; it must be an allowed host. |

Production trusts `X-Forwarded-Proto` from the reverse proxy; this is fixed in `tosca_api/settings/production.py` and has no variable.

## Database

| Variable | Used by | Required | Default | Meaning |
|---|---|---|---|---|
| `PG_HOST` | Django settings, tests | Yes | none | Database host. |
| `PG_DOCKER_PORT` | Django settings | Yes | none | Database port as the API reaches it. |
| `PG_DATABASE` | Django settings, Compose (db) | Yes | none | Database name. |
| `PG_API_USER` | Django settings, Compose (db) | Yes | `tosca_api` in the init script | Role the API connects as. |
| `PG_API_PASSWORD` | Django settings, Compose (db) | Yes | secret, no default | Password of the API role. |
| `PG_GS_USER` | Compose (db) | Yes, in Compose | `tosca_gs` in the init script | Role GeoServer connects as. |
| `PG_GS_PASSWORD` | Compose (db) | Yes, in Compose | secret, no default | Password of the GeoServer role. |
| `PG_SUPERUSER` | Compose (db) | Yes, in Compose | none | PostgreSQL superuser; creates the roles and schemas on first start. |
| `PG_SUPERPASS` | Compose (db) | Yes, in Compose | secret, no default | Password of the superuser. |
| `PG_SCHEMA_API` | Django settings, Compose (db) | No | `public` in Django; `api_schema` in the init script | Schema of the API tables, first on the search path. |
| `PG_SCHEMA_GEOSERVER` | Compose (db) | No | `gs_auth_role_schema` | Schema of GeoServer's role tables. |
| `PG_SCHEMA_GIS` | Django settings, Compose (db) | No | `public` in Django; `gis_schema` in the init script | Schema of published layers. |
| `PG_SCHEMA_JDBCCONF` | Compose (db) | No | `gs_jdbcconfig_schema` | Schema of GeoServer's JDBC configuration. |
| `DB_CONN_MAX_AGE` | Django settings | No | `60` | Seconds a connection is reused; `0` opens one per request. |
| `DB_STATEMENT_TIMEOUT_MS` | Django settings | No | `30000` | Milliseconds before PostgreSQL stops a running query. |
| `DATABASE_URL` | Compose (django) | No | none | Built by Compose; Django does not read it, it uses the `PG_*` variables. |

The init script `docker/postgis/init001.sh` creates the roles and schemas the first time the data volume is created. Changing a password later needs `make reconcile-postgis-service-passwords CONFIRM=1`.

## Keycloak and authentication

| Variable | Used by | Required | Default | Meaning |
|---|---|---|---|---|
| `KEYCLOAK_SERVER_URL` | Django settings | Production | set per installation | Base URL of the [Keycloak](../../GLOSSARY.md) server. |
| `KEYCLOAK_REALM` | Django settings | Production | development realm name | Realm that holds users and roles. |
| `KEYCLOAK_CLIENT_ID` | Django settings | Production | `django-dev` | Client id of the backend; check `E006` rejects the default. |
| `KEYCLOAK_CLIENT_SECRET` | Django settings | Production | secret, no default | Client secret; also used to read roles from Keycloak. |
| `KEYCLOAK_JWKS_URL` | Django settings | Production | derived from server URL and realm | Where signing keys are fetched; must belong to the same realm as the issuer. |
| `KEYCLOAK_ISSUER` | Django settings | Production | derived from server URL and realm | Expected `iss` of tokens. |
| `ALLOWED_TOKEN_AUDIENCES` | Django settings | Production | `django-dev,geoserver,account` | Comma-separated audiences or `azp` values a token may carry. |
| `ALLOWED_TOKEN_CLIENTS` | Django settings | No | `django-dev,geoserver,tosca-web` | Read into a setting that no code uses; see [Declared but not read](#declared-but-not-read). |
| `JWT_LEEWAY_SECONDS` | Django settings | No | `30` | Clock difference tolerated when checking `exp`, `iat` and `nbf`. |
| `KEYCLOAK_JWKS_CACHE_SECONDS` | Django settings | No | `3600` | Seconds signing keys stay in memory; an unknown key id refetches at once. |
| `KEYCLOAK_ADMIN_USER` | none | No | none | Declared in the templates; nothing reads it. |
| `KEYCLOAK_ADMIN_PASSWORD` | none | No | secret, no default | Declared in the templates; nothing reads it. |

## Organizations and permissions

| Variable | Used by | Required | Default | Meaning |
|---|---|---|---|---|
| `KEYCLOAK_DJANGO_STAFF_ROLES` | Django settings | No | `DJANGO_STAFF,DJANGO_SUPERADMIN` | Comma-separated roles that make a user staff. |
| `KEYCLOAK_DJANGO_SUPERUSER_ROLES` | Django settings | No | `DJANGO_SUPERADMIN` | Comma-separated roles that make a user a superuser. |

These two are not in the templates. Organization roles such as `ROLE_<ORG>_WRITER` are not configured here; see [Authentication and organizations](../architecture/auth-and-organizations.md).

## GeoServer

### Connection and addresses

| Variable | Used by | Required | Default | Meaning |
|---|---|---|---|---|
| `GEOSERVER_HOST` | Django settings, tests | Production | `localhost`; development: `geoserver` | Host the backend uses to reach GeoServer. |
| `GEOSERVER_PORT` | Django settings, Compose (django, geoserver), tests | No | `8080` | Port the backend uses; the development stack also publishes GeoServer on this host port. |
| `GEOSERVER_PUBLIC_URL` | Django settings, Compose (geoserver) | Production | empty | Address browsers use; `setup_default_engine` refuses to run in production without it. |
| `GEOSERVER_INTERNAL_URL` | none | No | none | Declared in the templates; nothing reads it. |
| `PROXY_BASE_URL` | Compose (geoserver) | Production | template: same as the public URL | Base URL GeoServer puts in links behind a reverse proxy; must match the public path. |
| `GEOSERVER_USE_HEADERS_PROXY_URL` | Compose (geoserver) | No | template: `true` | Use the proxy headers for generated links. |
| `GEOSERVER_SECURITY_MODE` | Compose (geoserver) | No | template: `default` | Optional preset; the `GEOSERVER_ENABLE_JDBC_*` flags are the source of truth. |
| `GEOSERVER_DATA_DIR` | Compose (geoserver) | No | `/geoserver_data/data` | Data directory inside the container. |
| `GEOSERVER_VERSION` | Compose (geoserver) | Yes, in Compose | template: `2.28.5` | Tag of the GeoServer image to pull. |
| `GEOSERVER_LOCAL_DATA_PATH` | Compose (geoserver) | No | empty directory | Development only: host path of local geodata, mounted at `/mnt/home`. |
| `INTERNAL_API_BASE_URL` | Django settings | No | local API URL | Read into a setting that no code uses; not in the templates. |

### Admin account

| Variable | Used by | Required | Default | Meaning |
|---|---|---|---|---|
| `GEOSERVER_ADMIN_USER` | Django settings, Compose (geoserver), tests | Yes | development value | GeoServer admin user name. |
| `GEOSERVER_ADMIN_PASSWORD` | Django settings, Compose (geoserver), tests | Production | secret, no default | GeoServer admin password; check `E007` rejects the development default. |
| `GEOSERVER_DISABLE_DEFAULT_ADMIN` | Compose (geoserver) | No | unset | Disable the built-in admin; unset, it is disabled when the user name is not `admin`. |

### JDBC and roles

| Variable | Used by | Required | Default | Meaning |
|---|---|---|---|---|
| `GEOSERVER_ENABLE_JDBC_ROLE` | Compose (geoserver) | No | template: `false` | Take role mappings from the database. |
| `GEOSERVER_ENABLE_JDBC_AUTH` | Compose (geoserver) | No | template: `false` | Sign users in from the database; implies JDBC role support. |
| `GEOSERVER_ENABLE_JDBC_CONFIG` | Compose (geoserver) | No | template: `false` | Store the catalog and configuration in JDBC. |
| `GEOSERVER_JDBC_EXTRA_ROLES` | Compose (geoserver) | No | empty | Extra roles for the JDBC role service. |
| `GEOSERVER_JDBC_CONFIG_IMPORT` | Compose (geoserver) | No | template: `false` | Import the existing configuration into JDBCConfig. |
| `GEOSERVER_DB_BACKEND` | Compose (geoserver) | No | template: `POSTGRES` | Database type for the JDBC services. |
| `GEOSERVER_DB_HOST` | Compose (geoserver) | Yes, in Compose | template: the database host | Database host; the production Compose file fixes it to `db`. |
| `GEOSERVER_DB_PORT` | Compose (geoserver) | Yes, in Compose | template: the container port | Database port; the production Compose file fixes it to `5432`. |
| `GEOSERVER_DB_NAME` | Compose (geoserver) | Yes, in Compose | template: the database name | Database name. |
| `GEOSERVER_DB_USER` | Compose (geoserver) | Yes, in Compose | template: the GeoServer role | Database user. |
| `GEOSERVER_DB_PASSWORD` | Compose (geoserver) | Yes, in Compose | secret, no default | Database password. |
| `GEOSERVER_DB_SCHEMA` | Compose (geoserver) | Yes, in Compose | template: the GeoServer schema | Schema of the role tables. |
| `GS_JDBC_URL` | Compose (geoserver) | No | template: built from the database values | JDBC URL with `currentSchema`. |
| `ENABLE_JDBC_CONFIG` | Compose (geoserver) | No | follows `GEOSERVER_ENABLE_JDBC_CONFIG` | Alias used by existing image scripts. |
| `ENABLE_JDBC_LOGIN` | Compose (geoserver) | No | follows `GEOSERVER_ENABLE_JDBC_AUTH` | Alias used by existing image scripts. |
| `JDBC_LOGIN_SERVICE_NAME` | Compose (geoserver) | No | template: `jdbc_login` | Name of the JDBC login service. |
| `JDBC_AUTH_SERVICE_NAME` | Compose (geoserver) | No | template: `jdbc_auth` | Name of the JDBC authentication service. |
| `GS_ROLE_SERVICE_NAME` | Compose (geoserver) | No | template: `jdbc_role` | Name of the JDBC role service. |
| `GS_ADMIN_ROLE` | Compose (geoserver) | No | template: `ADMIN` | Role that administers GeoServer. |
| `GS_GROUP_ADMIN_ROLE` | Compose (geoserver) | No | template: `GROUP_ADMIN` | Role that administers a group. |

### CORS and CSRF

| Variable | Used by | Required | Default | Meaning |
|---|---|---|---|---|
| `GEOSERVER_CORS_ENABLED` | Compose (geoserver) | No | template: `true` | Turn on CORS in GeoServer. |
| `GEOSERVER_CORS_ALLOWED_ORIGINS` | Compose (geoserver) | No | template: `*` | Origins GeoServer accepts; list the web app and GeoServer in production. |
| `GEOSERVER_CORS_ALLOWED_METHODS` | Compose (geoserver) | No | template: `GET,POST,PUT,DELETE,HEAD,OPTIONS` | Methods GeoServer accepts. |
| `GEOSERVER_CORS_ALLOWED_HEADERS` | Compose (geoserver) | No | template: `Authorization,Content-Type,X-Requested-With` | Headers GeoServer accepts. |
| `GEOSERVER_ALLOW_WILDCARD_CORS` | Compose (geoserver) | No | template: `true` | Allow `*` as an origin. |
| `GEOSERVER_CSRF_WHITELIST` | Compose (geoserver) | No | template: local names | Host names GeoServer accepts form posts from; add the public host in production. |
| `GEOSERVER_CSRF_DISABLED` | Compose (geoserver) | No | template: `true` | Turn off GeoServer's CSRF protection; keep it `false` in production. |

### JVM

| Variable | Used by | Required | Default | Meaning |
|---|---|---|---|---|
| `GEOSERVER_JVM_XMS` | Compose (geoserver) | No | template: `1G` | Initial heap size. |
| `GEOSERVER_JVM_XMX` | Compose (geoserver) | No | template: `2G` | Maximum heap size. |
| `JAVA_OPTS` | Compose (geoserver) | No | template: `-Xms512m -Xmx1024m` | Java options of the GeoServer process. |
| `DISK_QUOTA_ENABLED` | Compose (geoserver) | No | template: `false` | Turn on GeoServer disk quota. |

### Plugins

| Variable | Used by | Required | Default | Meaning |
|---|---|---|---|---|
| `OFFICIAL_PLUGINS` | Compose (geoserver) | No | template: `mbstyle,vectortiles` | Official extensions; a list that differs from the image's makes it download plugins at start. |
| `COMMUNITY_PLUGINS` | Compose (geoserver) | No | empty | Community modules, same rule. |
| `BUILD_JDBC_PLUGINS` | Compose (geoserver) | No | template: `false` | Set `true` only when building an image with JDBC config plugin support. |

## Object storage and media

See [Media storage](../architecture/media-storage.md) for how the storage aliases work.

> Note: presigned URLs last 3600 seconds. The value is fixed in code and has no variable.

| Variable | Used by | Required | Default | Meaning |
|---|---|---|---|---|
| `DJANGO_STORAGE_BACKEND` | Django settings | No | `filesystem` | `filesystem` or `s3`; production and both Compose files require `s3`. |
| `S3_ENDPOINT_URL` | Django settings | With `s3` | empty | Address of the object storage; it must work from the containers and from the browser. |
| `S3_REGION_NAME` | Django settings, Compose (garage) | No | `us-east-1`; development Compose: `garage` | Region name used when signing. |
| `S3_ACCESS_KEY_ID` | Django settings, Compose (garage) | With `s3` | secret, no default | Access key of the backend. |
| `S3_SECRET_ACCESS_KEY` | Django settings, Compose (garage) | With `s3` | secret, no default | Secret key of the backend. |
| `S3_BUCKET_NAME` | Django settings, Compose (garage) | With `s3` | none | Private bucket, alias `default`. |
| `S3_PUBLIC_BUCKET_NAME` | Django settings, Compose (garage) | With `s3` | none | Bucket of the alias `media_public`; objects are still read through presigned URLs. |
| `S3_ARCHIVE_BUCKET_NAME` | Django settings, Compose (garage) | Production | none | Bucket of the alias `media_archive`; unset, the alias is absent and check `E010` fails. |
| `S3_ADDRESSING_STYLE` | Django settings | No | `auto`; development Compose: `path` | `path`, `virtual` or `auto`; Garage uses `path`. |
| `S3_SIGNATURE_VERSION` | Django settings | No | `s3v4` | Signature protocol. |
| `MEDIA_PRIVATE_PREFIX` | Django settings | No | empty; development Compose: `media/originals/` | Key prefix inside the private bucket. |
| `MEDIA_DERIVATIVE_PREFIX` | Django settings | No | `derivatives/` | Read into a setting that no code uses; see [Declared but not read](#declared-but-not-read). |
| `GARAGE_IMAGE` | Compose (garage), build | No | `dxflrs/garage:v2.3.0` | Garage image of the development stack. |
| `GARAGE_RPC_SECRET` | Compose (garage) | Yes, Garage | secret; development Compose supplies a local placeholder | Cluster secret; generate with `openssl rand -hex 32`. |
| `GARAGE_ADMIN_TOKEN` | Compose (garage) | Yes, Garage | secret; development Compose supplies a local placeholder | Token of Garage's admin API; generate with `openssl rand -hex 32`. |
| `GARAGE_S3_PORT` | Compose (garage) | No | `3900` | Host port of the S3 API in the development stack. |
| `GARAGE_ADMIN_PORT` | Compose (garage) | No | `3903` | Host port of the admin API in the development stack. |

`GARAGE_S3_PORT` and `GARAGE_ADMIN_PORT` are not in the templates. The development Compose file also hands the `S3_*` values to Garage as `GARAGE_DEFAULT_*`, `GARAGE_*_BUCKET` and `GARAGE_ACCESS_KEY`; do not set those yourself.

## GeoSimulations

See [GeoSimulations setup](geosimulations-setup.md) for turning runs on.

| Variable | Used by | Required | Default | Meaning |
|---|---|---|---|---|
| `GEOSIMULATIONS_RUNS_ENABLED` | Django settings | No | `false` | Let users start runs and comparisons; needs a runner and the queue worker. |
| `GEOSIMULATIONS_ALLOW_ANONYMOUS_RUNS` | Django settings | No | `true` | Let visitors without sign-in start runs, within the anonymous quotas. |
| `GEOSIMULATIONS_OGC_API_ENABLED` | Django settings | No | `false` | Serve the OGC API - Processes facade at `/api/v1/ogcapi/`. |
| `GEOSIMULATIONS_OGC_API_ROLE` | Django settings | No | `simulation-api` | Role a Keycloak token needs to use the facade. |
| `GEOSIMULATIONS_CALLBACK_BASE_URL` | Django settings, Compose (django) | No | empty; development Compose: the `django` container on port 8000 | Base URL runners call back; its host is added to the allowed hosts. |
| `GEOSIMULATIONS_DATA_EXPORT_MAX_BYTES` | Django settings | No | `2147483648` | Largest GeoPackage exported to a runner from a data need. |
| `GEOSIMULATIONS_QUOTA_ANONYMOUS_ACTIVE` | Django settings | No | `2` | Active runs per anonymous client address. |
| `GEOSIMULATIONS_QUOTA_ANONYMOUS_DAILY` | Django settings | No | `6` | Runs per anonymous client address per 24 hours. |
| `GEOSIMULATIONS_QUOTA_ALL_ANONYMOUS_ACTIVE` | Django settings | No | `4` | Active runs of all anonymous clients together. |
| `GEOSIMULATIONS_QUOTA_ALL_ANONYMOUS_DAILY` | Django settings | No | `100` | Runs of all anonymous clients together per 24 hours. |
| `GEOSIMULATIONS_QUOTA_USER_ACTIVE` | Django settings | No | `2` | Active runs per user. |
| `GEOSIMULATIONS_QUOTA_USER_DAILY` | Django settings | No | `10` | Runs per user per 24 hours. |
| `GEOSIMULATIONS_QUOTA_ORG_ACTIVE` | Django settings | No | `5` | Active runs per organization. |
| `GEOSIMULATIONS_QUOTA_ORG_DAILY` | Django settings | No | `50` | Runs per organization per 24 hours. |
| `GEOSIMULATIONS_RETENTION_PRIVATE_DAYS` | Django settings | No | `30` | Days before unpublished private runs are deleted with their files. |
| `GEOSIMULATIONS_RETENTION_FAILED_DAYS` | Django settings | No | `7` | Days before failed started runs are deleted. |
| `GEOSIMULATIONS_RETENTION_UPLOAD_DAYS` | Django settings | No | `2` | Days before leftover packages and data exports are deleted. |
| `GEOSIMULATIONS_WORKER_POLL_SECONDS` | Django settings | No | `5` | Seconds between polls of an idle queue worker. |
| `GEOSIMULATIONS_WORKER_LOCK_TIMEOUT_SECONDS` | Django settings | No | `1800` | Seconds a job may be held before another queue worker retries it. |

The quota, retention and worker variables are not in the templates (the other variables are); see [Read but not declared](#read-but-not-declared).

## Task backend

| Variable | Used by | Required | Default | Meaning |
|---|---|---|---|---|
| `TOSCA_TASK_BACKEND` | Django settings, entrypoint, Compose (django) | No | `database` | `database` (Postgres queue) or `celery`; the development entrypoint installs the `celery` extra for `celery`. |
| `REDIS_URL` | Django settings, Compose (django) | With `celery` | empty | Redis address with password; switches the cache to Redis and is the Celery broker; secret. |
| `REDIS_PASSWORD` | Compose (redis) | With `celery` | secret, no default | Password of the Redis container; it refuses to start without one. |
| `REDIS_MAXMEMORY` | Compose (redis) | No | `256mb` | Memory limit of the Redis container. |
| `CELERY_TASK_TIME_LIMIT` | Django settings | No | `3600` | Seconds before a Celery task is stopped. |
| `CELERY_VISIBILITY_TIMEOUT` | Django settings | No | `7200` | Seconds before Redis redelivers a task; must exceed the longest task. |
| `CELERY_WORKER_CONCURRENCY` | Compose (celery-worker) | No | `2` | Worker processes. |

The optional services use the Compose profile `celery`. Production also needs the build argument `UV_EXTRAS`.

## Basemap

| Variable | Used by | Required | Default | Meaning |
|---|---|---|---|---|
| `BASEMAP_BASE_URL` | Django settings | No | empty | Basemap service for the GeoStory scene editor; empty falls back to OpenStreetMap tiles. |
| `BASEMAP_API_KEY` | Django settings | No | empty | Browser key of that service; it appears in the admin page. |
| `BASEMAP_STYLE_PATH` | Django settings | No | `styles/osm-bright.json` | Style path on the basemap service. |

## Rate limits

Rates use the DRF form `<count>/<unit>`, for example `30/minute`.

| Variable | Used by | Required | Default | Meaning |
|---|---|---|---|---|
| `THROTTLE_EDITORJS_UPLOAD` | Django settings | No | `30/minute` | Editor.js uploads, per user. |
| `THROTTLE_EDITORJS_MEDIA` | Django settings | No | `120/minute` | Editor.js media picker, per user. |
| `THROTTLE_OGC_EXECUTE` | Django settings | No | `30/minute` | OGC API calls that start a run, per user. |
| `THROTTLE_OGC_STATUS` | Django settings | No | `120/minute` | Every other OGC API call, per user. |

## Start-up switches

| Variable | Used by | Required | Default | Meaning |
|---|---|---|---|---|
| `RUN_SETUP_DEFAULT_ENGINE` | entrypoint | No | `true` | Production entrypoint: run `setup_default_engine`; the development entrypoint always runs it. |
| `RUN_DEFAULT_GEODATA_PROVIDER_SYNC_ON_STARTUP` | entrypoint | No | `true` | Pull the default engine's GeoServer resources into Django after start; set `false` only for maintenance. |
| `CONFIGURE_STORAGE_CORS_ON_STARTUP` | entrypoint | No | `false`; development Compose: `true` | Run `configure_storage_cors` so browsers may fetch presigned media. |
| `RUN_MIGRATIONS_ON_STARTUP` | entrypoint | No | `false` | Production entrypoint: migrate and create the cache table; the development entrypoint always does. |
| `RUN_COLLECTSTATIC_ON_STARTUP` | entrypoint | No | `true` | Production entrypoint: run `collectstatic`. |
| `RUN_UV_SYNC_ON_STARTUP` | entrypoint | No | `false` | Production entrypoint: run `uv sync` before start. |

`RUN_MIGRATIONS_ON_STARTUP`, `RUN_COLLECTSTATIC_ON_STARTUP` and `RUN_UV_SYNC_ON_STARTUP` are not in the templates.

## Docker Compose and ports

These variables configure the Compose files, not Django.

| Variable | Used by | Required | Default | Meaning |
|---|---|---|---|---|
| `COMPOSE_PROJECT_NAME` | Compose | No | template: `tosca_dev` or `tosca_prod` | Prefix of container, network and volume names. |
| `ENV_FILE` | Compose, Makefile | Yes | template: the file of the mode | Env file path; `make` always sets it to the file of the selected mode. |
| `PROD_MODE` | Compose (geoserver) | No | template: `false` or `true` | Passed to the GeoServer container; the backend does not read it. |
| `POSTGRES_HOST_PORT` | Compose (db) | No | template: `5441` | Host port of the development database; `PG_PORT` copies it. |
| `POSTGRES_CONTAINER_PORT` | Compose (db) | No | template: `5432` | Database port inside the network; `PG_DOCKER_PORT` copies it. |
| `PG_PORT` | Compose (db) | No | template: `${POSTGRES_HOST_PORT}` | Host port of the database in the development stack. |
| `DJANGO_PORT` | Compose (django) | Production | template: `8001` | Host port of the API in the production stack; development always uses `8000`. |
| `GEOSERVER_HOST_PORT` | Compose (geoserver) | No | `8585` | Host port of GeoServer in the production stack; development uses `GEOSERVER_PORT`. |
| `GEOSERVER_CONTAINER_PORT` | none | No | template: `8080` | Declared in the templates; nothing reads it. |
| `NGINX_HTTP_PORT` | Compose (nginx) | No | `80` | Host port of the public reverse proxy in the production stack. |
| `WEB_IMAGE` | Compose (web) | No | `nginx:1.27-alpine` | Image of the web app container in the production stack. |
| `DJANGO_IMAGE` | Compose (django) | No | `tosca-django-api:prod` | Name of the production API image; not in the templates. |
| `GUNICORN_WORKERS` | Compose (django) | No | `3` | Gunicorn worker processes in production. |
| `GUNICORN_THREADS` | Compose (django) | No | `2` | Threads per Gunicorn worker. |
| `GUNICORN_TIMEOUT` | Compose (django) | No | `120` | Seconds before Gunicorn restarts a silent worker. |

`GEOSERVER_VERSION`, the Garage and Redis variables, `CELERY_WORKER_CONCURRENCY` and `DJANGO_HEALTHCHECK_HOST` are in the groups above.

## Build arguments

| Variable | Used by | Required | Default | Meaning |
|---|---|---|---|---|
| `VERSION` | build | No | `dev` | Backend release baked into the image as `TOSCA_BACKEND_VERSION`; shown by `GET /api/version`. |
| `REVISION` | build | No | `unknown` | Git commit baked into the image as `TOSCA_BACKEND_REVISION`. |
| `UV_EXTRAS` | build, Compose (django) | No | empty | Set `--extra celery` to install Celery and Redis support in the production image. |
| `GARAGE_IMAGE` | build | No | `dxflrs/garage:v2.3.0` | Base image of the development Garage containers. |

`make image` sets `VERSION` and `REVISION`; a plain `docker build` gives `dev` and `unknown`.

## Tests

| Variable | Used by | Required | Default | Meaning |
|---|---|---|---|---|
| `S3_TEST_BUCKET_NAME` | tests, Compose (garage-bootstrap) | No | `tosca-media-test-private` | Private test bucket, so tests never write to real media. |
| `S3_TEST_PUBLIC_BUCKET_NAME` | tests, Compose (garage-bootstrap) | No | `tosca-media-test-public` | Public test bucket. |
| `S3_TEST_ARCHIVE_BUCKET_NAME` | tests, Compose (garage-bootstrap) | No | `tosca-media-test-archive` | Archive test bucket. |
| `DJANGO_TEST_MEDIA_ROOT` | tests | No | `/tmp/tosca-test-media` | Media directory when tests run on the filesystem backend; not in the templates. |
| `LIST_STATIC` | tests | No | unset | Any value makes `scripts/list_media_buckets.py` list the static aliases; not in the templates. |
| `POSTGIS_IMAGE` | tests | No | PostGIS 16 image of `scripts/ci/run.sh` | Database image of the CI script; not in the templates. |
| `PYTEST_ARGS` | tests | No | empty | Extra arguments of `scripts/ci/run.sh test`; not in the templates. |
| `RUFF_PATHS` | tests | No | `tosca_api` | Paths `scripts/ci/run.sh lint` checks; not in the templates. |
| `SMOKE_PORT` | tests | No | `18000` | Host port of the CI smoke test; not in the templates. |

Tests use the `PG_HOST`, `PG_API_USER`, `PG_API_PASSWORD` and `DB_STATEMENT_TIMEOUT_MS` values, with the fixed database `test_tosca`, and the `GEOSERVER_*` values for the integration tests. `GARAGE_IMAGE` also applies to the CI script. Run tests as described in [Testing](../development/testing.md).

## Differences between the two templates

Both templates declare the same variables. Only these values differ:

| Variable | Development template | Production template |
|---|---|---|
| `COMPOSE_PROJECT_NAME` | `tosca_dev` | `tosca_prod` |
| `ENV`, `ENV_TYPE`, `ENV_FILE`, `PROD_MODE` | `dev`, `development`, `.env.development`, `false` | `prod`, `production`, `.env.production`, `true` |
| `GEOSERVER_PUBLIC_URL`, `PROXY_BASE_URL` | local GeoServer address | example public address |
| `GEOSERVER_CSRF_WHITELIST` | local names | adds the public host |
| `DJANGO_DEBUG` | `True` | `False` |
| `DJANGO_ALLOWED_HOSTS`, `DJANGO_CORS_ALLOWED_ORIGINS`, `DJANGO_HEALTHCHECK_HOST` | local values | example domain values |

## Declared but not read

These names are in a template, but the backend code, the entrypoints and the Compose files of this repository do not use them.

Nothing reads them:

- `KEYCLOAK_ADMIN_USER` and `KEYCLOAK_ADMIN_PASSWORD`: the backend uses the client credentials.
- `GEOSERVER_INTERNAL_URL`: the backend builds the internal address from `GEOSERVER_HOST` and `GEOSERVER_PORT`.
- `GEOSERVER_CONTAINER_PORT`.

Read into a setting that no code uses:

- `ALLOWED_TOKEN_CLIENTS`: only `ALLOWED_TOKEN_AUDIENCES` checks tokens.
- `MEDIA_DERIVATIVE_PREFIX`.

Only used inside the template or passed on:

- `POSTGRES_HOST_PORT` and `POSTGRES_CONTAINER_PORT` feed other lines of the template.
- `DATABASE_URL` is built by Compose, but Django reads the `PG_*` variables.
- `DJANGO_PORT` has no effect in the development stack, `GEOSERVER_HOST_PORT` none in development, and `PG_PORT` none in production.
- `DJANGO_DEBUG` is read but overridden by both settings modules.
- Only the GeoServer image can read `PROD_MODE`, `GEOSERVER_USE_HEADERS_PROXY_URL`, `GEOSERVER_SECURITY_MODE` and the other GeoServer, JDBC, CORS, JVM and plugin variables; this repository passes them on and does not read them.

## Read but not declared

The code or Compose reads these, but neither template declares them. The defaults apply unless you add them.

| Variable | Read by |
|---|---|
| `GEOSIMULATIONS_QUOTA_*` (eight variables, see GeoSimulations) | Django settings |
| `GEOSIMULATIONS_RETENTION_*` (three variables) | Django settings |
| `GEOSIMULATIONS_WORKER_POLL_SECONDS`, `GEOSIMULATIONS_WORKER_LOCK_TIMEOUT_SECONDS` | Django settings |
| `JWT_LEEWAY_SECONDS`, `KEYCLOAK_JWKS_CACHE_SECONDS` | Django settings |
| `KEYCLOAK_DJANGO_STAFF_ROLES`, `KEYCLOAK_DJANGO_SUPERUSER_ROLES` | Django settings |
| `INTERNAL_API_BASE_URL` | Django settings (unused setting) |
| `TOSCA_VERSION`, `TOSCA_BACKEND_VERSION`, `TOSCA_BACKEND_REVISION` | `GET /api/version` |
| `RUN_MIGRATIONS_ON_STARTUP`, `RUN_COLLECTSTATIC_ON_STARTUP`, `RUN_UV_SYNC_ON_STARTUP` | entrypoint |
| `CONFIGURE_STORAGE_CORS_ON_STARTUP` | entrypoint (in no template) |
| `DJANGO_IMAGE`, `UV_EXTRAS`, `GARAGE_S3_PORT`, `GARAGE_ADMIN_PORT`, `REDIS_MAXMEMORY` | Compose |
| `DJANGO_TEST_MEDIA_ROOT`, `LIST_STATIC`, `POSTGIS_IMAGE`, `PYTEST_ARGS`, `RUFF_PATHS`, `SMOKE_PORT` | tests |

## In a platform installation

The [TOSCA platform repository](https://github.com/digitalcityscience/TOSCA) installs the backend from a released image with its own `.env.production`. That file has fewer variables, and the platform Compose file maps them onto the backend variables.

Platform variables that map to a different backend name:

| Platform variable | Backend variable |
|---|---|
| `TOSCA_GEOSERVER_URL` | `GEOSERVER_PUBLIC_URL`; for GeoServer also `PROXY_BASE_URL` |
| `TOSCA_STORAGE_URL` | `S3_ENDPOINT_URL` (the one-shot storage job uses the internal address) |
| `TOSCA_WEB_URL` | `DJANGO_CORS_ALLOWED_ORIGINS` (through the template value) |
| `PG_DATABASE`, `PG_API_USER`, `PG_API_PASSWORD` | also build `DATABASE_URL` |
| `PG_GS_USER`, `PG_GS_PASSWORD`, `PG_SCHEMA_GEOSERVER` | also `GEOSERVER_DB_USER`, `GEOSERVER_DB_PASSWORD`, `GEOSERVER_DB_SCHEMA` |
| `GEOSERVER_OFFICIAL_PLUGINS`, `GEOSERVER_COMMUNITY_PLUGINS` | `OFFICIAL_PLUGINS`, `COMMUNITY_PLUGINS` (GeoServer) |
| `GEOSERVER_ENABLE_JDBC_CONFIG`, `GEOSERVER_ENABLE_JDBC_AUTH` | also `ENABLE_JDBC_CONFIG`, `ENABLE_JDBC_LOGIN` (GeoServer) |
| `GEOSERVER_PORT` | none: it is the host port; the backend's `GEOSERVER_PORT` is fixed to `8080` |
| `DB_PORT` | none: host port of the database; the backend's `PG_DOCKER_PORT` is fixed to `5432` |
| `TOSCA_API_URL`, `WEB_KEYCLOAK_URL`, `WEB_KEYCLOAK_REALM`, `WEB_KEYCLOAK_CLIENT_ID` | the web app only, not the backend |
| `PUBLIC_HOST`, `LOCAL_HOST_ALIAS`, `BIND_ADDRESS`, `WEB_PORT`, `API_PORT`, `STORAGE_PORT` | Compose only |

Backend variables passed under the same name, with the backend default when the platform leaves them out: `DJANGO_SECRET_KEY`, `FIELD_ENCRYPTION_KEY`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CORS_ALLOWED_ORIGINS`, `DJANGO_HEALTHCHECK_HOST`, `GUNICORN_WORKERS`, `GUNICORN_THREADS`, `GUNICORN_TIMEOUT`, `PG_DATABASE`, `PG_API_USER`, `PG_API_PASSWORD`, `PG_GS_USER`, `PG_GS_PASSWORD`, `PG_SCHEMA_API`, `PG_SCHEMA_GEOSERVER`, `PG_SCHEMA_GIS`, `PG_SCHEMA_JDBCCONF`, `DB_CONN_MAX_AGE`, `DB_STATEMENT_TIMEOUT_MS`, `GEOSERVER_ADMIN_USER`, `GEOSERVER_ADMIN_PASSWORD`, `GEOSERVER_SECURITY_MODE`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `S3_BUCKET_NAME`, `S3_PUBLIC_BUCKET_NAME`, `S3_ARCHIVE_BUCKET_NAME`, `MEDIA_PRIVATE_PREFIX`, `MEDIA_DERIVATIVE_PREFIX`, `THROTTLE_EDITORJS_UPLOAD`, `THROTTLE_EDITORJS_MEDIA`, `KEYCLOAK_SERVER_URL`, `KEYCLOAK_REALM`, `KEYCLOAK_CLIENT_ID`, `KEYCLOAK_CLIENT_SECRET`, `KEYCLOAK_JWKS_URL`, `KEYCLOAK_ISSUER`, `ALLOWED_TOKEN_AUDIENCES`, `ALLOWED_TOKEN_CLIENTS`, `GEOSIMULATIONS_RUNS_ENABLED`, `GEOSIMULATIONS_ALLOW_ANONYMOUS_RUNS`, `RUN_SETUP_DEFAULT_ENGINE`, `RUN_DEFAULT_GEODATA_PROVIDER_SYNC_ON_STARTUP`, `TOSCA_VERSION`.

> Note: the platform default of `GEOSIMULATIONS_ALLOW_ANONYMOUS_RUNS` is `false`; the backend default is `true`.

Backend variables the platform sets to fixed values:

- `ENV=prod`, `ENV_TYPE=production`, `PROD_MODE=true` and `DJANGO_SETTINGS_MODULE=tosca_api.settings.production`.
- `DJANGO_DEBUG=False` and `DJANGO_CORS_ALLOW_CREDENTIALS=true`.
- `DJANGO_STATIC_URL`, `DJANGO_STATIC_ROOT`, `DJANGO_MEDIA_URL` and `DJANGO_MEDIA_ROOT`.
- `PG_HOST=db` and `PG_DOCKER_PORT=5432`.
- `GEOSERVER_HOST=geoserver`, `GEOSERVER_PORT=8080`, `GEOSERVER_INTERNAL_URL` and `GEOSERVER_DATA_DIR`.
- `GEOSERVER_DB_HOST`, `GEOSERVER_DB_PORT`, `GEOSERVER_DB_NAME`, `GEOSERVER_DB_USER`, `GEOSERVER_DB_PASSWORD` and `GEOSERVER_DB_SCHEMA`, built from the `PG_*` values.
- `DJANGO_STORAGE_BACKEND=s3`, `S3_REGION_NAME=garage` and `S3_ADDRESSING_STYLE=path`, `S3_SIGNATURE_VERSION=s3v4`.
- `RUN_MIGRATIONS_ON_STARTUP=false` and `CONFIGURE_STORAGE_CORS_ON_STARTUP=false`; one-shot jobs migrate and configure storage instead.

For GeoServer the platform also fixes `GEOSERVER_USE_HEADERS_PROXY_URL`, the CORS methods and headers, `GEOSERVER_ALLOW_WILDCARD_CORS=false`, `GEOSERVER_CSRF_DISABLED=false`, `BUILD_JDBC_PLUGINS`, `GEOSERVER_JDBC_CONFIG_IMPORT`, `GEOSERVER_JDBC_EXTRA_ROLES`, the JDBC service and role names, `GEOSERVER_DB_BACKEND`, `GS_JDBC_URL` and `DISK_QUOTA_ENABLED`.

Backend variables the platform does not pass, so the backend default applies: `REDIS_URL`, `TOSCA_TASK_BACKEND`, the `CELERY_*` variables, all `BASEMAP_*`, `THROTTLE_OGC_*`, `KEYCLOAK_DJANGO_*_ROLES`, `JWT_LEEWAY_SECONDS`, `KEYCLOAK_JWKS_CACHE_SECONDS`, `INTERNAL_API_BASE_URL`, `RUN_COLLECTSTATIC_ON_STARTUP`, `RUN_UV_SYNC_ON_STARTUP`, and all `GEOSIMULATIONS_*` except the two above, including `GEOSIMULATIONS_OGC_API_ENABLED`, the quotas, the retention days, the worker timings and `GEOSIMULATIONS_CALLBACK_BASE_URL`. The `GEOSERVER_JVM_*` pair and the JDBC enable flags are optional there and default to the template values.

## Related

- [Setup and configuration](setup-and-configuration.md)
- [Backend image and start-up](deployment.md)
- [GeoSimulations setup](geosimulations-setup.md)
- [Media storage](../architecture/media-storage.md)
- [Authentication and organizations](../architecture/auth-and-organizations.md)
- [Glossary](../../GLOSSARY.md)
