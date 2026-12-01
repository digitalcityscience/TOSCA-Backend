# Architecture overview

The TOSCA backend is a Django and Django REST Framework application. It stores spatial and content data in PostGIS, publishes geodata layers through GeoServer, authenticates users against Keycloak, keeps media in S3-compatible object storage, and serves a JSON API and the Django admin. The web app reads from the API and loads map data directly from GeoServer and from external services.

The backend is one component of the TOSCA platform, which runs the backend, the web app, GeoServer, PostgreSQL/PostGIS and object storage together. The [TOSCA repository](https://github.com/digitalcityscience/TOSCA) installs the platform and pins the component versions that belong together. This page describes the backend only.

For component versions and the Django app list, see [tech-stack.md](tech-stack.md).

## Building blocks

### Components

```mermaid
flowchart LR
    Browser["Browser / web app"] -->|"/api/v1, /admin"| Django["Django API"]
    Browser -->|"OIDC login, JWT"| KC["Keycloak"]
    Browser -->|"WMS, WMTS, vector tiles"| GS["GeoServer"]
    Browser -->|"presigned media URLs"| S3[("Object storage")]
    Browser -->|"OGC API, SensorThings"| Ext["External services"]
    Django -->|"SQL"| DB[("PostgreSQL / PostGIS")]
    Django -->|"REST admin API"| GS
    Django -->|"validate JWT (JWKS)"| KC
    Django -->|"S3 API"| S3
    GS -->|"JDBC"| DB
    Django -.->|"optional"| Redis[("Redis")]
    Worker["Celery or simulation worker"] -.-> Redis
    Worker --> DB
    Worker -->|"runs"| Sim["Simulation runners"]
```

- **Django API.** Serves `/api/v1/`, the Django admin, health endpoints and the OpenAPI documents. It holds all business rules.
- **PostgreSQL / PostGIS.** The only database. Application tables and published spatial tables live here. GeoServer reads the spatial tables.
- **GeoServer.** Renders and serves published layers. Django configures it through its REST API: workspaces, stores, layers, styles, access rules and roles.
- **Keycloak.** Identity provider. Users sign in with it, and Django validates its bearer tokens. It runs outside the compose files.
- **Object storage.** Holds uploaded media. The filesystem backend is also available.
- **Redis and Celery (optional).** Replace the database cache and the database job queue. See "Optional parts" in [tech-stack.md](tech-stack.md).
- **Simulation runners.** Execute simulation jobs for the geosimulations app. They are optional.

In `docker-compose-prod.yml`, an nginx container is the public entry point. It forwards API and admin requests to Django and serves the web app. A platform installation made from the TOSCA repository publishes Django and the web app on their own ports and has no nginx container.

### Feature areas

| Feature | Django apps | Architecture page |
| --- | --- | --- |
| Geodata engines, layer catalog, external catalogs | `geodata_providers`, `catalog_api`, `external_catalog` | [geodata.md](geodata.md) | [catalog.md](../api/catalog.md) |
| Sign-in, roles, organizations, entitlements | `authentication`, `organizations` | [auth-and-organizations.md](auth-and-organizations.md) | none |
| Media assets and object storage | `core` | [media-storage.md](media-storage.md) | none |
| Campaigns, GeoStories, events, rich content, footer, feedback, feature links | `campaigns`, `geostories`, `events`, `geocontext`, `footer`, `feedback`, `featurelinks` | [content.md](content.md) | [geostories.md](../api/geostories.md), [events.md](../api/events.md), [event-filters.md](../api/event-filters.md), [footer.md](../api/footer.md) |
| Simulations and the OGC API - Processes facade | `geosimulations`, `ogcapi` | [geosimulations.md](geosimulations.md) | [geosimulations.md](../api/geosimulations.md), [geosimulations-profile.md](../api/geosimulations-profile.md), [geosimulations-data-needs.md](../api/geosimulations-data-needs.md), [geostories-simulation-results.md](../api/geostories-simulation-results.md) |

### Where things live in the code

```text
tosca_api/
  settings/      base.py plus development.py, production.py, test.py
  urls.py        root URL configuration
  views.py       health (healthz, readyz) and version endpoints
  middleware.py  CORS middleware
  celery.py      Celery app, used only with the celery task backend
  apps/          one Django app per feature area
  apps/core/     shared base model, pagination, permissions, media helpers, task backend
```

- `tosca_api/urls.py` mounts every app under `/api/v1/`. The catalog is under `/api/v1/catalog/`. Swagger UI is at `/api/v1/docs/`.
- Most apps follow the same layout: `models.py`, `serializers.py`, `views.py`, `urls.py`, `admin.py`. Larger apps add a `services/` package for business logic and `management/commands/` for operations.
- `docker-compose-dev.yml` and `docker-compose-prod.yml` define the runtime containers. `docker/` holds the images and entrypoint scripts.

## How it works

### Request path

Public read, for example a catalog request:

1. The browser sends `GET /api/v1/...` without credentials.
2. Django runs the middleware chain, then matches the path in `tosca_api/urls.py`.
3. The DRF view is open to anonymous callers. It resolves the caller as anonymous.
4. The view calls a query service, which filters rows to what an anonymous caller may see.
5. A serializer or builder returns JSON. The response varies on `Authorization`, so shared caches do not mix callers.

Authenticated admin or write request:

1. The browser signs in with Keycloak and sends `Authorization: Bearer <JWT>`. The Django admin uses Keycloak single sign-on instead of a local login form.
2. `KeycloakTokenAuthentication` validates the token against the realm keys and loads the user.
3. Permission classes check the caller's roles and organization for the object.
4. The service layer writes to PostGIS. Where a model has a remote twin, the service also calls GeoServer or object storage. Saving a workspace, for example, pushes its access rules to GeoServer in the same transaction.
5. The response returns the saved resource.

## Configuration

- Settings read `.env.development` when `ENV=dev` and `.env.production` when `ENV=prod`. Create them from the `.example` templates.

## Related

- [Tech stack](tech-stack.md)
- Database schema: the [interactive schema explorer](../visuals/database-schema.html) and the [ArchiMate model](tosca-schema-archimate.xml) are both generated by `make docs-schema`.
- [Geodata](geodata.md), [Authentication, authorization and organizations](auth-and-organizations.md), [Media storage](media-storage.md), [Content](content.md), [GeoSimulations](geosimulations.md)
- API pages: [catalog](../api/catalog.md), [GeoStories](../api/geostories.md), [events](../api/events.md), [footer](../api/footer.md), [GeoSimulations](../api/geosimulations.md)
- [TOSCA repository](https://github.com/digitalcityscience/TOSCA)
- [Glossary](../../GLOSSARY.md)
