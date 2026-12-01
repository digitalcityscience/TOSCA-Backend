# API getting started

What every caller of the [TOSCA backend](../../GLOSSARY.md) HTTP API needs to know first: addresses, the machine-readable contract, conventions for requests, pagination, errors and limits. The feature pages rely on this page and do not repeat it.

## Base URL and versioning

Every endpoint of the API is under `/api/v1/`. The address of an [installation](../../GLOSSARY.md) is set when it is deployed. This documentation writes it as the placeholder `https://<your-tosca-api>`:

```http
GET https://<your-tosca-api>/api/v1/footer/
```

Ask the operator of the installation for the real address.

### The machine-readable contract

The backend publishes its own OpenAPI 3 schema. It is generated from the code, so it lists every route, parameter and status code.

| Path | What it serves |
|---|---|
| `GET /api/v1/schema/` | The OpenAPI schema. YAML by default; add `?format=json` for JSON. |
| `GET /api/v1/docs/` | Swagger UI, to read and try the endpoints. |
| `GET /api/v1/redoc/` | ReDoc, a read-only view of the same schema. |

These pages describe what the schema cannot express: who sees what and the rules behind errors. Use the schema to generate clients.

## Authentication

1. Get an access token from the Keycloak realm of the installation.
2. Send it as `Authorization: Bearer <access token>`.
3. Without a token a request is anonymous.

Details are in [API authentication](authentication.md). Most reads are public; writes need a token. An invalid token is refused with `401` even on a public endpoint.

| Feature | Page | Anonymous read | Writes |
|---|---|---|---|
| Catalog | [catalog.md](catalog.md) | Yes, public items only | None; the API is read-only. |
| Events and event series | [events.md](events.md), [event-filters.md](event-filters.md) | Yes, published and public events | Bearer token, role of the owning organization. |
| GeoStories | [geostories.md](geostories.md) | Yes, published stories | Bearer token and a model permission in the organization. |
| Footer | [footer.md](footer.md) | Yes | None; the API is read-only. |
| GeoSimulations | [geosimulations.md](geosimulations.md) | Yes, visible models, runs and comparisons | Starting runs: Bearer or DRF token; anonymous visitors only while `GEOSIMULATIONS_ALLOW_ANONYMOUS_RUNS` is on. |

> Note: `/api/v1/campaigns/` is not public: every call needs a token and the `view` capability. `/api/v1/content/editorjs/` serves the Django admin editor and needs a token. `GET /api/v1/media/derivative/` is public and takes no token.

## Conventions

- **Format.** Requests and responses are JSON (`Content-Type: application/json`). Uploads use `multipart/form-data` where a page says so.
- **Trailing slashes.** Resources registered by a router end in `/`: `/api/v1/events/`. The catalog (`/api/v1/catalog/...`), the OGC facade (`/api/v1/ogcapi/...`), `/healthz`, `/readyz` and `/api/version` end without one. Write each path exactly as the pages do. Django's `APPEND_SLASH` default is on, so a `GET` to a router path without the slash is redirected with `301`; a slash added to a path that has none answers `404`. Send writes to the exact path.
- **Ids.** Resources use UUIDs (version 7) in paths and bodies, such as `/api/v1/stories/{story_uuid}/`. Catalog paths also use names (`workspace_name`, `layer_name`) and slugs.
- **Date and time.** Date-times are ISO 8601 in UTC with a `Z` suffix: `2026-06-19T17:00:00Z`. The server time zone is `UTC` and time zone support is on.
- **GeoJSON.** Map data uses GeoJSON with WGS 84 coordinates, longitude first. Endpoints that take or return geometry say so on their page.
- **Unknown paths.** A path that matches no route returns Django's `404` page, not JSON.

### Filtering and ordering

There is no shared mechanism: the backend does not use `django-filter`, and no list takes a generic `ordering` or `search` parameter. Each list has a fixed order and its own query parameters, listed on its page. `campaign_id` recurs on stories and feedback.

### Caching

Only a few endpoints set cache headers.

| Endpoint | Headers |
|---|---|
| Footer | `Cache-Control: no-cache` and an `ETag`. Send `If-None-Match` to get `304`. See [footer.md](footer.md#caching). |
| Catalog | `Vary: Authorization` on every answer. Answers for a signed-in caller who sees more than the public catalog are `private, no-store`. Legends and sprites carry an `ETag` and are cached as immutable. |
| `GET /api/v1/media/derivative/` | `Cache-Control: public, max-age=31536000, immutable`. |

### CORS

Browsers may call the API from the origins in `DJANGO_CORS_ALLOWED_ORIGINS`. `DJANGO_CORS_ALLOW_CREDENTIALS` controls whether credentials are allowed. The preflight answer allows the methods `DELETE`, `GET`, `OPTIONS`, `PATCH`, `POST`, `PUT` and the headers `accept`, `authorization`, `content-type`, `origin`, `x-csrftoken`, `x-requested-with`. A web app on another origin must be listed in the setting.

## Pagination

The default class in `REST_FRAMEWORK` is page-number pagination (`page`, `page_size`, at most 100). No mounted list uses it: every paginated list sets its own class.

| Endpoint group | Style | Parameters | Response envelope |
|---|---|---|---|
| `GET /api/v1/campaigns/`, `/api/v1/stories/` | Cursor, 20 per page, newest first (`-created_at`) | `cursor` | `next`, `previous`, `results` |
| `GET /api/v1/events/` | Cursor, 20 per page, by `start_datetime` | `cursor` | `next`, `previous`, `results` |
| `GET /api/v1/geosimulations/` | Cursor, 20 per page, by `title` | `cursor` | `next`, `previous`, `results` |
| `GET /api/v1/geosimulations/runs/`, `/comparisons/` | Cursor, 20 per page, newest first | `cursor` | `next`, `previous`, `results` |
| `GET /api/v1/content/editorjs/media/` | Limit and offset, default and maximum `100` | `limit`, `offset` | `count`, `next`, `previous`, `results` |
| `GET /api/v1/ogcapi/processes`, `/jobs` | Limit and offset, default `10`, maximum `100` | `limit`, `offset` | A named array (`processes` or `jobs`) and `links` with `self` and `next` |
| Catalog, event registries, event map, footer | Not paginated | None | See the feature page |

Cursor pages have no `count`, and the page size cannot be changed. Follow `next` until it is `null`; do not build the `cursor` value yourself.

```json
{ "next": "https://<your-tosca-api>/api/v1/stories/?cursor=cD0yMDI2...", "previous": null, "results": [] }
```

## Errors

The backend has no custom DRF exception handler, apart from the OGC facade. Errors use the DRF default shapes.

A single message:

```json
{ "detail": "Authentication credentials were not provided." }
```

A validation error (`400`) is keyed by field. A message about the whole object uses `non_field_errors`:

```json
{ "title": ["This field is required."], "campaign": ["Invalid pk - object does not exist."] }
```

| Status | Meaning here |
|---|---|
| `400` | The body or a query parameter is invalid. |
| `401` | No valid credentials where they are required, or an invalid or expired token anywhere. The answer carries `WWW-Authenticate: Bearer realm="api"`. Get a new token and retry. |
| `403` | Signed in, but the role or model permission does not allow the action. |
| `404` | The object does not exist, is not visible to the caller, or belongs to another organization. The API does not tell these apart. |
| `405` | The method is not allowed on a read-only resource. |
| `429` | A throttle or run quota is reached. `Retry-After` gives the seconds to wait. |

Objects outside the caller's organization answer `404`, not `403`, so their existence is not disclosed.

The OGC facade under `/api/v1/ogcapi/` answers every error as an RFC 7807 shaped exception document:

```json
{ "type": "https://www.rfc-editor.org/rfc/rfc9110#section-15.5.5", "title": "Not Found", "status": 404, "detail": "Not found." }
```

Feature pages list their own errors; [geosimulations.md](geosimulations.md#errors) describes both formats in full.

## Rate limits

No throttle applies to the API as a whole. These limits exist, all per signed-in user:

| Scope | Applies to | Setting |
|---|---|---|
| `editorjs_upload` | Editor.js image upload by file and by URL | `THROTTLE_EDITORJS_UPLOAD` |
| `editorjs_media` | Editor.js media library listing | `THROTTLE_EDITORJS_MEDIA` |
| `ogc_execute` | Starting a run through the OGC facade | `THROTTLE_OGC_EXECUTE` |
| `ogc_status` | Every other OGC facade call | `THROTTLE_OGC_STATUS` |

Each setting holds a DRF rate such as `<count>/minute`. A throttled request answers `429` with `{"detail": "Request was throttled. Expected available in <n> seconds."}` and `Retry-After`.

Starting simulation runs has its own quotas per user, organization, client address and all anonymous visitors: the `GEOSIMULATIONS_QUOTA_*` settings. See [geosimulations.md](geosimulations.md).

## Health and version

These three endpoints need no token, answer `GET` and are not under `/api/v1/`.

| Path | Answer |
|---|---|
| `GET /healthz` | `200` `{"status": "ok"}` whenever the process runs. It checks nothing else. |
| `GET /readyz` | `200` `{"status": "ok"}` when the database is reachable, otherwise `503` `{"status": "unavailable", "error": "database unreachable"}`. |
| `GET /api/version` | The running release, as below. |

```json
{ "component": "tosca-backend", "version": "dev", "revision": "unknown", "platform_version": "" }
```

`version` and `revision` are set when the image is built. `platform_version` is the platform release the installation belongs to, and is empty when it is not set.

## Related

- [API authentication](authentication.md)
- [Catalog API](catalog.md), [Events API](events.md), [Event filters API](event-filters.md), [Footer API](footer.md)
- [GeoSimulations API](geosimulations.md), [Simulation profile 1](geosimulations-profile.md), [data needs](geosimulations-data-needs.md)
- [GeoStories API](geostories.md), [Simulation results in GeoStories](geostories-simulation-results.md)
- [Architecture overview](../architecture/overview.md)
- [Glossary](../../GLOSSARY.md)
