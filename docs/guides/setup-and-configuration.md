# Setup and configuration

How you work with the Django database, the environment files, Keycloak login and the GeoServer container of the local stack.

This page covers the backend's own development stack. For installing the whole platform, use the [TOSCA repository](https://github.com/digitalcityscience/TOSCA).

## Before you start

- Docker, and a checkout of this repository.
- The development stack from the [README](../../README.md#quick-start): `make initialize-project` has run once.
- The active environment: run `make which-env` to see it.

## Steps

### Apply database migrations

Treat migrations as part of your normal development loop.

After you pull code, switching branches, or enabling a feature that adds model fields:

```bash
make django-migrate
```

For one app only:

```bash
make django-migrate APP=geodata_providers
```

To create migrations after model changes:

```bash
make django-makemigrations
make django-migrate
```

`migrate` also creates the shared cache table (`tosca_cache`), which request throttling needs when no Redis is configured.

If the admin raises a database error like `column ... does not exist`, first check migration state and apply pending migrations:

```bash
docker compose --env-file .env.development -f docker-compose-dev.yml exec django \
  uv run python manage.py showmigrations geodata_providers

make django-migrate
```

### Set up the environment files

Every TOSCA repository uses one rule: the committed template is `.env.<mode>.example`, your copy is `.env.<mode>`, and the mode is written out in full.

| Template (committed) | Your copy (never committed) | Used by |
|---|---|---|
| `.env.development.example` | `.env.development` | `ENV=dev`, `docker-compose-dev.yml` |
| `.env.production.example` | `.env.production` | `ENV=prod`, `docker-compose-prod.yml` |

There is no plain `.env`, `.env.dev`, `.env.prod` or `.env.example`. The templates hold placeholders only (every credential is `CHANGE_ME_...`) and define the same variables; a test keeps them in step, so add a new variable to both.

A pre-commit hook blocks committing any `.env*` file other than the two templates. Set it up once per clone:

```bash
uv sync --group dev
uv run pre-commit install
```

### Rotate the PostgreSQL service-role passwords

`PG_API_PASSWORD` and `PG_GS_PASSWORD` are used when the PostgreSQL volume is first initialized. Changing either value later does not change the existing role, because the volume persists across container recreation.

After you change either value in the selected environment file, apply it explicitly:

```bash
make reconcile-postgis-service-passwords CONFIRM=1
make restart
```

The command updates the existing `tosca_api` and `tosca_gs` service roles from the selected environment and never prints their passwords. It fails if the database has not been initialized. It is not part of `make up` or container start-up, so a stale or wrongly selected environment cannot rotate credentials silently.

The command streams its script from the checkout where you run `make` and forwards the selected environment, so it does not depend on which worktree created the running `db` container.

### Configure Keycloak login

The Keycloak client's valid redirect URIs and the realm's browser security headers must both allow the public Django callback origin.

Chrome can stop after the Keycloak login POST if the realm `Content-Security-Policy` does not allow the Django site in `form-action`. In Network this looks like Keycloak returning `302 Found` with a `Location` header pointing at `/accounts/oidc/.../callback/`, but Chrome never makes the callback request. Firefox can be more forgiving, and a refresh can work because the Keycloak session already exists.

In Keycloak, open this realm setting:

```text
Realm settings -> Security defenses -> Headers -> Content-Security-Policy
```

The `form-action` directive must include the Django public origin. For several subdomains, keep the policy explicit:

```text
form-action 'self' https://<django-public-origin> https://<other-allowed-origin>
```

If all trusted installations live below one DNS zone that you control, a wildcard works, but it is broader than an explicit list:

```text
form-action 'self' https://*.example.org
```

### Pin the GeoServer image

Development and production both use the published GeoServer image from GitHub Container Registry. Pin `GEOSERVER_VERSION` in the active environment file to the same tested release in both environments, and do not use `latest` when you need reproducible installations.

Changes to the GeoServer image belong in the [geoserver_docker repository](https://github.com/digitalcityscience/geoserver_docker). Publish and test a new image there, then update `GEOSERVER_VERSION` here.

### Set the GeoServer admin account

Set the GeoServer admin credentials in the active environment file:

```dotenv
GEOSERVER_ADMIN_USER=<admin-user>
GEOSERVER_ADMIN_PASSWORD=<admin-password>
```

On first start the container uses GeoServer's built-in account only as a bootstrap credential. It then creates or updates `GEOSERVER_ADMIN_USER`, grants `ADMIN`, and by default disables the built-in `admin` user when the configured user is not `admin`.

### Set the GeoServer JDBC flags

The JDBC flags are related but independent:

```dotenv
GEOSERVER_ENABLE_JDBC_ROLE=true
GEOSERVER_ENABLE_JDBC_AUTH=false
GEOSERVER_ENABLE_JDBC_CONFIG=false
```

- `GEOSERVER_ENABLE_JDBC_ROLE=true` enables JDBC role service files and role mapping into PostgreSQL.
- `GEOSERVER_ENABLE_JDBC_AUTH=true` enables JDBC user/group service and auth provider. It implies role support.
- `GEOSERVER_ENABLE_JDBC_CONFIG=true` enables the advanced JDBCConfig catalog path.

JDBC set-up is part of the published GeoServer image. Configure it with the `GEOSERVER_ENABLE_JDBC_*` flags; the geoserver_docker repository documents the image.

## Check the result

- `make django-migrate` reports no pending migrations, and the admin pages open without database errors.
- `make which-env` names the environment file you edited.
- `make ps` shows the `django`, `db` and `geoserver` containers running.

## Related

- [Architecture overview](../architecture/overview.md)
- [Backend image and start-up](deployment.md)
- [Testing](../development/testing.md)
- [Configuration reference](configuration-reference.md)
- [Glossary](../../GLOSSARY.md)
