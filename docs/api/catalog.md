# Catalog API

Read-only API for the layers, layer groups, styles and sprites of the active engines, and for the external catalog of remote OGC services. It is the metadata source for the web app.

Field-level reference: the `catalog` and `catalog: external` sections of the API reference at `/api/v1/docs/` (Swagger UI) or `/api/v1/redoc/`. How the data gets here: [Geodata sync and catalog](../visuals/geodata-sync-catalog.html).

## Authentication

Every endpoint is `GET` and needs no token. A Keycloak Bearer token widens what is listed. An invalid token returns `401` even on these public endpoints.

| Caller | Sees |
|---|---|
| Anonymous, or signed in without an organization | Published items with `is_public=true` in workspaces with public visibility. |
| Signed in with an organization | The same, plus all published layers and layer groups of the workspaces of their own organization, public or not. |
| Platform-exempt (role `DJANGO_SUPERADMIN`) | Everything published. |

Every response has `Vary: Authorization`. A response that shows a signed-in caller more than the public view is sent with `Cache-Control: private, no-store`.

## Endpoints

All paths are under `/api/v1/catalog/` and have no trailing slash. No list is paginated. `{provider_id}` is the id of an engine (`GeodataEngine`). `{workspace_name}`, `{layer_name}` and `{group_name}` are names used in the engine, not UUIDs. `{style_ref}` is a style UUID or a style name.

| Method and path | Purpose |
|---|---|
| `GET /api/v1/catalog/providers` | Active engines. |
| `GET /api/v1/catalog/providers/{provider_id}/workspaces` | Visible workspaces. |
| `GET /api/v1/catalog/providers/{provider_id}/layers` | Visible layers and layer groups of the engine. |
| `GET /api/v1/catalog/providers/{provider_id}/workspaces/{workspace_name}/layers` | Visible layers and layer groups of one workspace. |
| `GET /api/v1/catalog/providers/{provider_id}/workspaces/{workspace_name}/layers/{layer_name}` | Layer info. |
| `GET /api/v1/catalog/providers/{provider_id}/workspaces/{workspace_name}/resources/{layer_name}` | Layer resource detail. |
| `GET /api/v1/catalog/providers/{provider_id}/workspaces/{workspace_name}/groups/{group_name}` | Layer group detail with the MapLibre render manifest. |
| `GET /api/v1/catalog/providers/{provider_id}/workspaces/{workspace_name}/groups/{group_name}/legend` | Legend image of a layer group. |
| `GET /api/v1/catalog/providers/{provider_id}/styles` | Styles of the engine. |
| `GET /api/v1/catalog/providers/{provider_id}/styles/{style_ref}` | One style, as MBStyle JSON or SLD XML. |
| `GET /api/v1/catalog/providers/{provider_id}/sprites/{sprite_id}{ext}` | Sprite index or image, redirecting to the hashed URL. `{ext}` is `.json`, `.png`, `@2x.json` or `@2x.png`. |
| `GET /api/v1/catalog/providers/{provider_id}/sprites/{sprite_id}/{content_hash}{ext}` | The same, hashed and immutable. |
| `GET /api/v1/catalog/external-services` | External services. |
| `GET /api/v1/catalog/external-categories` | Curated external categories. |
| `GET /api/v1/catalog/external-categories/{slug}` | One category with its items. |

There are no engine-independent routes such as `/api/v1/catalog/layers`. Every read after `providers` is scoped to one engine.

## Rules

Visibility:

- Only active engines are listed. An inactive or unknown engine returns `404`.
- A layer is listed only when it is published and neither its layer, store nor workspace has sync state `FAILED` or `STALE`.
- A workspace is listed only when it holds at least one visible layer or layer group.
- A layer group is listed only when it has at least two members, and every member is a visible, published layer with an active, valid style assignment of the format its data type needs.
- Styles are listed when they are global, in a public workspace, or in a workspace of the caller's organization. Only valid styles with content are served. Sprites are served for valid sprites of active engines.

Engine URLs and map data:

- `base_url` of an engine is its public URL, never the internal connection URL.
- Map tiles and features are requested from the engine (GeoServer) directly, not through the TOSCA backend. The `sources` of a layer group already carry the full tile URLs.

Database or engine:

- Provider, workspace and layer lists, layer group detail, styles, sprites and the external catalog are served from the database.
- Layer info and layer resource detail also call the engine live, best effort. When it cannot be reached, TOSCA answers from its own records, with empty bounding boxes in the resource detail.

Layer group detail:

- The `sources`, `layers`, `styles` and `sprites` keys are the render manifest: pass them to a MapLibre map. Vector layers styled with MBStyle use WMTS vector tiles; rasters and SLD styled layers use tiled WMS.
- `legend.url` ends in `?v=<content_hash>`.

Styles and sprites:

- `{style_ref}` as a name picks the style of that name on the engine, preferring the default engine and the most recently updated style.
- An MBStyle that has a sprite carries the absolute, hashed sprite URL without extension as `sprite`. MapLibre appends `.json`, `.png`, `@2x.json` or `@2x.png`.
- The unhashed sprite routes answer `302` to the hashed route of the current revision, with `Cache-Control: no-cache`. The hashed routes return the asset with `ETag` set to the content hash and `Cache-Control: public, max-age=31536000, immutable`. An outdated hash returns `404`. The `@2x` routes return the 1x asset when the sprite has no 2x image.
- The legend has `ETag` set to its content hash and an immutable `Cache-Control` (`public` for public groups in public workspaces, otherwise `private`).
- Responses are JSON, except SLD styles (XML), legends and sprite images (PNG), and sprite redirects.

External catalog:

- It lists remote OGC API Features and SensorThings services, grouped into curated categories. TOSCA serves metadata only.
- Rows are listed when active and public. Signed-in callers also see rows with visibility `PRIVATE`. A category is listed only when it has at least one listed item, and an item only when its category and its service are listed. This controls only what TOSCA lists: the remote data stays publicly reachable.
- Services are ordered by `title`, then `slug`; categories and items by `display_order`, then `title`.

## Errors

Errors use the DRF body shape `{"detail": "..."}`, see [Getting started](getting-started.md). A malformed UUID in a path matches no route and returns the standard Django `404`.

| Status | When |
|---|---|
| `404` | Unknown or inactive engine, or an item that is missing or not visible. A client needs the `detail` text only to tell cases apart: `Provider not found.`, `Workspace not found.`, `Layer not found.` (layer info) or `Layer resource not found.` (resource detail), `Layer group not found.`, `Layer group legend not found.` (no legend), `Style not found.`, `Sprite not found.`, `Sprite revision not found.` (outdated hash), `Category not found.` |
| `404` | A sprite stem without extension: `Append .json or .png to the sprite URL.` |
| `406` | An SLD style requested with an `Accept` header that names `application/json` and not XML or `*/*`: `SLD styles are not available as JSON.` |

## Related

- [Geodata architecture](../architecture/geodata.md)
- [Style profile 1](style-profile.md): the `tosca:` metadata keys in styles and render layers
- [Geodata sync and catalog](../visuals/geodata-sync-catalog.html)
- [Events API](events.md) and [GeoStories API](geostories.md): both embed layer summaries that point to the catalog.
- [Glossary](../../GLOSSARY.md)
