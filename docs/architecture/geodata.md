# Geodata

TOSCA manages geodata through a registered engine, in practice a GeoServer. Staff users register an engine, TOSCA mirrors its workspaces, stores, styles and layers, and publishes layers from PostGIS tables. The web app reads the result through a read-only catalog API. Remote OGC API Features and SensorThings services are listed through a separate catalog that never stores their data.

## Building blocks

All paths are under `tosca_api/apps/`.

| Piece | Module | Role |
| --- | --- | --- |
| `GeodataEngine` | `geodata_providers/models.py` | An engine. Holds an internal URL for Django, a public URL for browsers, encrypted admin credentials, `is_active` and `is_default`. |
| `Workspace` | `geodata_providers/models.py` | Namespace for stores and layers. Belongs to an engine and an organization. Visibility is `private` or `public`. |
| `Store` | `geodata_providers/models.py` | A data source. A PostGIS store backs published layers. File and GeoTIFF stores also exist. |
| `Layer` | `geodata_providers/models.py` | A PostGIS table or view, with geometry, SRID, bounds, attributes, `is_public` and a publishing state. |
| `Style`, `LayerStyleAssignment`, `SpriteAsset` | `geodata_providers/models.py` | SLD or MBStyle styles, their assignment to layers, and MapLibre sprite sheets. |
| `LayerGroup`, `LayerGroupMember` | `geodata_providers/models.py` | An ordered set of layers shown as one catalog item. |
| `SyncStateMixin` | `geodata_providers/models.py` | Adds `sync_state`, `last_sync_at`, `last_sync_error`, `remote_identifier` and `remote_hash` to the models above. |
| `GeoServerClient` | `geodata_providers/geoserver/client.py` | REST client for GeoServer. Built by `engine_factory.py`. |
| Command services | `geodata_providers/services/commands/` | Create, update, publish and delete engines, workspaces, stores, layers and groups. They call GeoServer and update sync state. |
| `GeoServerSyncService` | `geodata_providers/sync_service.py` | Pulls GeoServer state into Django. Delegates to the syncers in `geodata_providers/sync/`. |
| `GeoServerSecuritySyncService` | `geodata_providers/security_sync.py` | Pushes a workspace's access rules to GeoServer. Triggered by `signals.py`. |
| Role sync | `geodata_providers/role_sync.py` | Mirrors reader and writer roles from the role registry into GeoServer. |
| PostGIS inspector | `geodata_providers/postgis_inspector.py` | Reads table, column and extent metadata from a store's database. |
| Query services | `geodata_providers/services/queries/` | Read helpers used by the catalog. |
| Catalog views | `catalog_api/views.py`, `catalog_api/urls.py` | The read-only v1 API. |
| Visibility rules | `catalog_api/services/v1/visibility_service.py` | Decides what each caller sees. |
| Payload builders | `catalog_api/services/v1/` | Build GeoServer-shaped layer payloads and MapLibre render manifests. |
| External catalog | `external_catalog/` | Services, categories and items for remote data, plus their API. |

## How it works

### How data flows

```mermaid
sequenceDiagram
    participant Admin as Staff user (Django admin)
    participant Django
    participant GS as GeoServer
    participant DB as PostGIS
    participant Web as Web app
    Admin->>Django: register engine, workspace, store
    Django->>GS: create workspace and store (REST)
    Django->>GS: push access rules for the workspace
    Admin->>Django: publish layer
    Django->>DB: read table metadata and extent
    Django->>GS: publish feature type, verify it
    Django->>Django: save Layer as PUBLISHED, SYNCED
    Admin->>Django: sync engine
    Django->>GS: list workspaces, stores, styles, layers
    Django->>Django: create, update or delete mirrored rows
    Web->>Django: GET /api/v1/catalog/providers/...
    Django->>Django: filter by caller visibility
    Django-->>Web: layers, groups, styles, sprites
    Web->>GS: load map data from the engine public URL
```

1. A staff user creates a `GeodataEngine` in the Django admin. The default engine can also be created from environment settings with `manage.py setup_default_engine`.
2. The staff user creates workspaces and PostGIS stores. The command services create them in GeoServer and record the sync state.
3. Saving a workspace, or changing its organization or visibility, pushes three access rules to GeoServer: read, write and admin. If the push fails, the save is rolled back.
4. The staff user publishes a layer from a PostGIS table. `LayerService` creates the feature type in GeoServer, verifies it, reads the extent and attributes, and stores the layer as `PUBLISHED`.
5. An engine sync pulls workspaces, stores, styles and layers from GeoServer into Django, in that order. It creates new rows and deletes rows that no longer exist remotely. Run it from the admin action **Sync selected providers into the local catalog** or with `manage.py sync_geoserver` (`--default`, `--engine`, `--dry-run`). `manage.py sync_geoengine_dev` is a development helper.
6. The catalog API lists only active engines. A layer is listed when it is `PUBLISHED`, its workspace and store are not `FAILED` or `STALE`, and the caller may see it. Groups need at least two members and no invalid member.
7. Catalog responses carry `base_url`, the engine's public URL. The web app loads tiles and images from GeoServer using that address.

#### Who sees what

- Anonymous callers see public layers and groups in public workspaces.
- Members of an organization also see everything published in their organization's workspaces, private ones included. This matches the GeoServer rules.
- Superusers see everything published.
- Answers for callers who see more than the public catalog are sent with `Cache-Control: private, no-store`.

#### Catalog endpoints

Under `/api/v1/catalog/`: engines (path segment `providers`), workspaces, layers, layer info and resource detail, layer groups and their legends, styles, and sprites. Sprite and style assets can be requested with a content hash and are cached as immutable. The full contract is in [catalog.md](../api/catalog.md).

#### Roles in GeoServer

`manage.py sync_geoserver_roles` and the **Sync with Keycloak** admin button copy the active reader and writer roles from the role registry into each engine's GeoServer role service, and delete deactivated ones. Roles that are not in the registry are never touched.

### External catalogs

The `external_catalog` app lists data from remote services. It supports two service types: OGC API Features and OGC SensorThings. It has no stores, tables or GeoServer objects.

- **Register.** In the Django admin, create an `ExternalService` with a type, base URL, organization, visibility and capability flags (full load, live updates, server filters). SensorThings services can have an MQTT URL.
- **Index.** The **Load catalog** admin action reads every OGC collection or SensorThings layer of the service into `ServiceSource` rows. It runs in a background thread, or as a Celery task when `TOSCA_TASK_BACKEND=celery`. `manage.py load_external_catalog` does the same.
- **Curate.** A staff user builds a `Category` and adds `CategoryItem` rows from the index. Each item is one OGC collection or one SensorThings layer. Title and description are copied from the index.
- **Check.** **Check availability** and `manage.py check_external_catalog` confirm that each item still exists at its service and store the feature or datastream count and an availability state.
- **Read.** `GET /api/v1/catalog/external-services`, `external-categories` and `external-categories/<slug>` return rows from the database only. Public requests see active, public rows. Signed-in requests also see private ones. A category appears only if it has a listed item. The browser fetches features and observations straight from the remote service.
- **Server-side calls.** Indexing and checks go through `external_catalog/remote.py`. It talks only to the service's own host, refuses non-public addresses unless `DEBUG` is on, limits redirects, time and response size, and caches results in the Django cache.

## Configuration

| Name | Used for |
| --- | --- |
| `GEOSERVER_HOST`, `GEOSERVER_PORT` | Internal address of GeoServer, read by `setup_default_engine`. |
| `GEOSERVER_PUBLIC_URL` | Public address stored on the default engine. |
| `GEOSERVER_ADMIN_USER`, `GEOSERVER_ADMIN_PASSWORD` | Credentials stored (encrypted) on the default engine. |
| `GEOSERVER_VERSION` | GeoServer image tag in the compose files. |
| `RUN_SETUP_DEFAULT_ENGINE` | Container startup runs `setup_default_engine` (production entrypoint). |
| `RUN_DEFAULT_GEODATA_PROVIDER_SYNC_ON_STARTUP` | Container startup runs `sync_geoserver --default`. |
| `TOSCA_TASK_BACKEND`, `REDIS_URL` | Background thread or Celery for catalog loads and checks; cache backend. |
| `DEBUG` | Lets external services use local addresses. |

Engines created in the admin carry their own URLs and credentials. See `.env.development.example` and `.env.production.example` for the full variable list.

## Related

- [Catalog API](../api/catalog.md)
- [User guide: geodata](../guides/user-guide/geodata.md)
- [User guide: external data](../guides/user-guide/external-data.md)
- [Content: feature links](content.md#linking-to-layers-and-other-features)
- [Interactive diagram: geodata from GeoServer to the web app](../visuals/geodata-sync-catalog.html)
- [Style profile 1](../api/style-profile.md)
- [Glossary](../../GLOSSARY.md)
