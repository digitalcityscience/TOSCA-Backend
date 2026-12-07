# GeoStories API

The HTTP contract for reading and writing [GeoStories](../../GLOSSARY.md): story lists, story detail with Editor.js content, and the map scenes that change as a reader scrolls.

Field-level reference: the `geostories` section of the API reference at `/api/v1/docs/` (Swagger UI) or `/api/v1/redoc/`. The `campaigns`, `content` and `media` sections cover the related operations listed below. GeoStories are authored in the Django admin; the write endpoints exist for programmatic use.

## Authentication

Reads are open. Writes need a bearer token.

```http
Authorization: Bearer <access-token>
```

| Caller | What `GET /api/v1/stories/` and the detail return |
| --- | --- |
| Anonymous, or authenticated without an organization | Published stories of public campaigns. |
| Authenticated member of an organization | The above, plus every story of the organization's own campaigns, whatever its status. |
| Platform-exempt roles (superadmin) | All stories. |

A GeoStory has no visibility field; a private campaign keeps its stories private. A story outside the caller's visibility answers `404`, not `403`.

Writes need both:

- the Django model permission for the action, derived from the caller's role level in the story's organization;
- a role in the organization that owns the story's campaign. The `campaign` in the payload must belong to the caller's organization (exempt roles may use any), otherwise the request fails with `400` on `campaign`.

## Endpoints

| Method and path | Purpose |
| --- | --- |
| `GET /api/v1/stories/` | List stories. Optional `?campaign_id=<uuid>`. |
| `GET /api/v1/stories/{story_uuid}/` | Story detail: content, scenes, map and links. |
| `POST /api/v1/stories/` | Create a story. |
| `PUT /api/v1/stories/{story_uuid}/` | Replace a story. |
| `PATCH /api/v1/stories/{story_uuid}/` | Update a story. |
| `DELETE /api/v1/stories/{story_uuid}/` | Delete a story. |
| `GET /api/v1/campaigns/{campaign_uuid}/` | Campaign display data; the story only carries the `campaign` UUID. |
| `POST /api/v1/content/editorjs/upload-by-file/` | Upload an inline Editor.js image. |
| `POST /api/v1/content/editorjs/upload-by-url/` | Download and store a remote image. |
| `GET /api/v1/content/editorjs/media/` | List uploaded images for a picker. |
| `GET /api/v1/media/derivative/` | WebP or AVIF derivative of a stored image. |

## Rules

### Lists and writes

- The list uses cursor pagination (`next`, `previous`, `results`), newest first, 20 per page. List items are slim: no `status`, `content`, `scenes`, `map`, `layers` or `feature_links`.
- Writable fields: `title`, `summary`, `about_author`, `content`, `hero_image`, `hero_image_alt`, `status`, `campaign`. Send JSON, or multipart form data to upload `hero_image`. `hero_image_alt` is required whenever `hero_image` is set.
- The author is the caller. Scenes and their layers are not writable through the API; a `layers` field in a write payload is ignored.
- `content` is validated as Editor.js. Inline text is sanitized. Every `mapScene` anchor must reference one of the story's scenes, each at most once, and each `simulationResult` block must reference a presentation of the story, once.

### Content and scene anchors

- Block types: `paragraph`, `header`, `list`, `quote`, `delimiter`, `code`, `image`, `mapScene` and `simulationResult`. A `mapScene` block has no visible content, only `data.scene_id`; the backend strips other keys.
- The active scene is the nearest `mapScene` anchor at or above the block being read, else the first scene. A scene other than the first without an anchor is never shown.
- Each `simulationResult` block is expanded on read with a `presentation` (caption, view, source, output). `presentation` is `null` when the run or comparison is no longer shown in the story. Result formats: [Simulation results in GeoStories](geostories-simulation-results.md).
- Inline image `data.file.url` values may be relative (`/media/...`); `width`, `height` and `mime` are set by the server.

### Scenes

A scene is a captured map state: camera, transition, catalog layers with a pinned style, and an optional [GeoSimulations](geosimulations.md) run. Scenes are ordered and unique per story. Layers in a scene are unique per layer and style assignment, and a scene layer and the scene simulation cannot share a display order. A layer must be public, published and not failed or stale in sync; one that loses that state after authoring is omitted from `layers`, `render_layers`, `legend` and `map`.

- Stories created before scenes exist have one scene titled "Overview" with no camera and no anchors.
- `camera.center`, `zoom` and `bounds` may be `null`; the scene then fits the map to its layers. A scene with no `render_layers` shows only the basemap.
- `map` holds the sources, styles and sprites shared by all scenes, so a client loads each source once. Everything needed to draw the map is embedded; no catalog or GeoServer lookups are required. Full style documents are at `map.styles[*].href`.
- `render_layers` are ordered MapLibre layers, bottom to top. Use paint and filters as given: style rules, scene opacity and feature selection are already applied. `metadata["tosca:member-id"]` maps a render layer to its entry in `scene.layers`.
- Feature selection `only` merges a filter into the layers; `highlight` adds overlay layers with `metadata["tosca:role"] = "highlight"`. Both apply to vector-tile layers only.
- How a layer is drawn follows its pinned style:

  | Layer data | Style | Drawn as | Feature selection |
  | --- | --- | --- | --- |
  | Vector | MBStyle | WMTS vector tiles, styled in the browser | Yes |
  | Vector | SLD | WMS images from GeoServer | No |
  | Raster (GeoTIFF) | SLD | WMS images from GeoServer | No |

- Vector-tile sources carry `bounds` when GeoServer reported one; without it GeoWebCache answers tiles outside the layer with `400`. Icon names in render layers are unprefixed; with one entry in `map.sprites`, that sprite applies.
- Interactive diagram: [GeoStory scenes](../visuals/geostory-scenes.html).

### Scene simulation

- `simulation` is `null` when the scene has none, or when the run or its simulation model is no longer published. `replay` is `null` when only map layers are shown.
- Simulation layers draw above the scene's catalog layers. Both share one bottom-to-top stack; the simulation `display_order` differs from every catalog layer's.
- `map_outputs` and `replay.output` have the shapes of the run outputs in [GeoSimulations API](geosimulations.md#outputs). `start_s` and `end_s` are seconds since `time.start`; `playback_rate` is simulated seconds per real second.

### Media and links

- `hero_image_url` is absolute and may be `null`. Story payloads do not embed derivative URLs: the `src` of the derivative endpoint is the storage path of the media URL (`geostories/<id>/hero/<file>.jpg`).
- Media URLs (hero image, inline images, simulation files) are presigned and short-lived in S3 mode. All simulation file URLs share one `url_expires_at` per response; when a file answers `403`, fetch the story again.
- `feature_links` lists outgoing links as ids and target types only. Fetch a target by `target_type`: `geostory` at `/api/v1/stories/{id}/`, `event` at `/api/v1/events/{id}/`, `geofeedback` at `/api/v1/feedback/{id}/`.
- `layers` on the detail is deprecated: the distinct layer and style pairs across all scenes, for clients that predate scenes.

## Errors

General shapes: [Getting started](getting-started.md). Feature-specific cases:

| Status | When | Body |
| --- | --- | --- |
| `400` | Invalid write payload. | Field errors, for example `{"campaign": ["Campaign does not belong to your organization."]}`; invalid `content` is reported under `content`. |
| `404` | Unknown story, or one outside the caller's visibility. | `{"detail": "Not found."}` |
| `400`, `404`, `501` | Derivative endpoint: missing `src` or `fmt` or an unsupported format or width; original missing; encoder unavailable. | `{"detail": "..."}` |
| `400`, `429` | Editor.js uploads: failures use `{"success": 0, "error": "..."}`; uploads are rate-limited per user. | |

## Related

- [Content architecture](../architecture/content.md)
- [Simulation results in GeoStories](geostories-simulation-results.md)
- [GeoSimulations API](geosimulations.md)
- [Events API](events.md)
- [Catalog API](catalog.md)
- [Interactive diagram: GeoStory scenes](../visuals/geostory-scenes.html)
- [Style profile 1](style-profile.md)
- [Glossary](../../GLOSSARY.md)
