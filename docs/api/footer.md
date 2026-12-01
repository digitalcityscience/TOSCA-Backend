# Footer API

Public endpoints that serve the published [footer](../../GLOSSARY.md): logos, document links and the content of each document.

Field-level reference: the `footer` section of the API reference at `/api/v1/docs/` (Swagger UI) or `/api/v1/redoc/`.

## Authentication

None. Both endpoints are public and read-only.

## Endpoints

| Method and path | Returns |
|---|---|
| `GET /api/v1/footer/` | The published footer with its logos and document links. |
| `GET /api/v1/footer/documents/{slug}/` | One document with its Editor.js `content`. |

## Rules

- Only one footer snapshot is published at a time; both endpoints serve it. `logos` and `documents` are sorted by `display_order`, with no limit on their number.
- The footer response carries no document `content`. Fetch each document by the `slug` from `documents[]`.
- When no footer is published, `GET /api/v1/footer/` answers `200` with `{"footer": null}` and no `ETag`.
- Media URLs inside document `content` are resolved to absolute URLs. Block types follow [GeoStories API](geostories.md).

### Caching

Both responses send `Cache-Control: no-cache` and `ETag: "footer-<footer_id>-<version>"`. Send the value back in `If-None-Match` to get `304` with an empty body. The ETag belongs to the footer, so publishing a new version changes it for both endpoints. The document endpoint compares `If-None-Match` before it looks up the slug.

## Errors

General shapes: [Getting started](getting-started.md).

| Status | When | Body |
|---|---|---|
| `404` | `GET /api/v1/footer/documents/{slug}/`: no footer is published, or the slug is not in the published footer. | `{"detail": "..."}` |

## Related

- [Content architecture](../architecture/content.md)
- [GeoStories API](geostories.md): Editor.js content.
- [Glossary](../../GLOSSARY.md)
