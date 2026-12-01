# Media storage

Uploaded images are stored through Django storage aliases. In local mode the aliases use the filesystem. In S3 mode each alias is a bucket on an S3-compatible server such as Garage. A `MediaAsset` row records each file, its owner and the alias that holds it. When a campaign, story or event changes state, the file moves to the matching alias.

## Building blocks

| Module | Purpose |
|---|---|
| `settings/base.py` | `build_storage_config` creates the storage aliases `default`, `media_public` and `media_archive`. |
| `core/models.py` | `MediaAsset`: path, mime type, size, dimensions, uploader, `owner_org`, `campaign`, `storage_alias`. |
| `geocontext/views.py` | Editor.js image upload (file and URL) and the image library. |
| `core/image_policy.py` | Image checks: JPEG, PNG or WebP, read from the file header, at most 8 MB, size bounds. |
| `core/media_ownership.py` | Links uploads to a campaign and organization once saved content embeds them. |
| `core/media_paths.py` | Resolves the owning entity of an asset and builds canonical paths. |
| `core/media_lifecycle.py` | Chooses the alias an asset belongs in and moves the object. |
| `core/media_lifecycle_signals.py`, `core/content_asset_signals.py` | Run the lifecycle and the ownership link on save. |
| `core/editorjs.py` | Validates image blocks and replaces stored URLs with current ones when content is rendered. |
| `core/image_derivatives.py`, `core/views.py` | Resized WebP and AVIF copies on demand. |
| `core/management/commands/` | `init_storage`, `backfill_media_aliases`, `migrate_media_paths`, `migrate_media_to_storage`, `reconcile_editorjs_media`. |

## How it works

### Path and ownership model

Aliases:

| Alias | `MediaAsset.storage_alias` | Holds |
|---|---|---|
| `default` | `default` | Private media. All new uploads start here. |
| `media_public` | `media_public` | Media of a public campaign and a published entity. |
| `media_archive` | `media_archive` | Media of an archived campaign or story. Exists only when `S3_ARCHIVE_BUCKET_NAME` is set. |

In S3 mode no bucket allows anonymous reads. Every alias hands out presigned URLs. "Public" means that TOSCA serves the URL for published content. It does not mean the bucket is open.

Object keys:

- A new Editor.js upload is stored at `geocontext/editorjs/<uuid>/<random>.<ext>`.
- A GeoStory hero image is stored at `geostories/<story-id>/hero/<random>.<ext>`.
- After `migrate_media_paths`, assets with a known campaign use keys that carry ownership:
  - `orgs/<org-slug>/campaigns/<campaign-id>/stories/<story-id>/<file>`
  - `orgs/<org-slug>/campaigns/<campaign-id>/events/<event-id>/<file>`
  - `orgs/<org-slug>/campaigns/<campaign-id>/feedback/<feedback-id>/<file>`
  - `orgs/<org-slug>/campaigns/<campaign-id>/misc/<file>`
- `misc` holds assets that belong to a campaign but not to one entity, for example the default content of an event series.
- The key is the same in every bucket. Only the alias changes when a file moves.
- `MEDIA_PRIVATE_PREFIX` is prepended to keys in the `default` bucket.

Ownership: `owner_org` and `campaign` can be empty. An upload has no owner until a saved story, event, event series or feedback item embeds it. Then the asset takes that item's campaign and organization. Assets without a campaign stay private.

Target alias of an asset:

1. Campaign archived: `media_archive`.
2. Owning story archived: `media_archive`.
3. Campaign public and the owning story, event or feedback item published: `media_public`. Feedback must also be public. An asset with no single owner (`misc`) follows the campaign alone.
4. Otherwise: `default`.

The image library lists only the caller's own uploads and images of the caller's organization. Superusers see all.

### Life of a file

```mermaid
flowchart TD
    A[Client uploads image] --> B[Validate type and size]
    B --> C[Save to default alias]
    C --> D[MediaAsset row created]
    D --> E[URL returned to client]
    E --> F[Author saves content with the image]
    F --> G[Asset linked to campaign and organization]
    G --> H{Target alias}
    H -->|private| I[default]
    H -->|published and public| J[media_public]
    H -->|archived| K[media_archive]
    J --> L[Status change moves object]
    K --> L
    I --> L
    L --> M[Copy, check size, update row, delete source]
```

1. The client posts a file or a URL to `content/editorjs/upload-by-file/` or `content/editorjs/upload-by-url/`. Both need a logged-in user and are rate limited. A URL download refuses private and internal addresses.
2. `validate_inline_image` checks the file. The bytes are stored unchanged.
3. The file is saved to the `default` alias and a `MediaAsset` row is created. If the row cannot be written, the object is deleted again.
4. The response holds a URL. In S3 mode it is a presigned URL valid for 3600 seconds. In local mode it is a path under `DJANGO_MEDIA_URL`.
5. When the story, event, event series or feedback content is saved, the content is checked and stored URLs are normalized to a path under the media URL. After the transaction commits, referenced assets without a campaign are linked to the campaign and organization. Each linked asset moves to its target alias.
6. Hero images are written straight to the alias that fits the story and campaign state.
7. When a campaign's `status` or `visibility`, or a story's, event's or feedback item's `status` (feedback also `visibility`), changes, `MediaLifecycleService` re-evaluates the affected assets. A move copies the object, compares sizes, updates `storage_alias`, then deletes the source. If a step fails, the source stays and the failure is logged.
8. When content is rendered, `render_content_media_urls` reads the current alias from `MediaAsset` and creates a fresh URL for it.
9. A derivative is requested separately through the endpoint described under "Image derivative endpoint".

Files are deleted only in two cases: the clean-up after a failed upload and the source delete at the end of a move. Deleting a `MediaAsset` row or a campaign does not delete the object.

Management commands:

- `init_storage` creates missing buckets and applies the storage CORS rules. It does nothing in local mode.
- `configure_storage_cors` applies the browser CORS rules for `DJANGO_CORS_ALLOWED_ORIGINS`. The Docker entrypoints run it.
- `migrate_media_to_storage [--dry-run] [--verify] [--rollback <report>]` copies files from `MEDIA_ROOT` into the configured storages.
- `migrate_media_paths [--apply]` moves assets to the canonical key scheme. Dry run is the default.
- `backfill_media_aliases [--apply]` moves existing assets to the alias their state requires. Dry run is the default.
- `reconcile_editorjs_media [--apply] [--strict]` compares stored `geocontext/editorjs/` objects with `MediaAsset` rows. With `--apply` it creates missing rows and repairs aliases. It reports missing objects.

### Image derivative endpoint

`GET /api/v1/media/derivative/?src=<path>&fmt=webp|avif&w=480|960|1440|1920` is served by `ImageDerivativeView` in `core/views.py`, which uses `core/image_derivatives.py`.

- The view sets no authentication and no permission classes, so the endpoint answers every caller.
- `src` and `fmt` are required. `w` is optional; without it the original size is kept. `src` must be a relative path whose segments are not empty, `.` or `..`.
- The view reads the original and writes the derivative through `default_storage`, which is the `default` alias. It does not look up a `MediaAsset` row, and it does not check `owner_org`, `campaign` or `storage_alias`. Any key in the `default` alias can be requested.
- The first request encodes the image with Pillow and saves it at `derivatives/<sha1 of src>/<w or original>.<fmt>` in the `default` alias. A later request for the same path, format and width returns the stored file. Images wider than `w` are scaled down; smaller images are not enlarged.
- The response carries `Cache-Control: public, max-age=31536000, immutable`.
- Status codes: `400` for a missing `src` or `fmt`, an unsupported format or width, or an invalid path; `404` when the original is not in the `default` alias; `501` when the encoder for the format is not available.
- The setting `MEDIA_DERIVATIVE_PREFIX` is defined in `settings/base.py`; this code does not read it.

## Configuration

| Setting / environment variable | Use |
|---|---|
| `DJANGO_STORAGE_BACKEND` | `filesystem` (default) or `s3`. |
| `DJANGO_MEDIA_URL`, `DJANGO_MEDIA_ROOT` | URL prefix and directory for local mode. |
| `S3_ENDPOINT_URL`, `S3_REGION_NAME` | S3 server and region. |
| `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | Access key of the application. |
| `S3_BUCKET_NAME` | Private bucket (`default`). Required in S3 mode. |
| `S3_PUBLIC_BUCKET_NAME` | Bucket for `media_public`. Required in S3 mode. |
| `S3_ARCHIVE_BUCKET_NAME` | Bucket for `media_archive`. Optional. |
| `S3_ADDRESSING_STYLE`, `S3_SIGNATURE_VERSION` | `auto` and `s3v4` by default. Garage commonly uses `path`. |
| `MEDIA_PRIVATE_PREFIX` | Key prefix in the private bucket. |
| `DJANGO_CORS_ALLOWED_ORIGINS` | Origins for the bucket CORS rules. |
| `THROTTLE_EDITORJS_UPLOAD`, `THROTTLE_EDITORJS_MEDIA` | Rate limits for upload and library endpoints. |

In local mode all three aliases use the filesystem under `MEDIA_ROOT`. Set these values in `.env.development` or `.env.production`. The templates are `.env.development.example` and `.env.production.example`.

## Related

- [Content](content.md)
- [Authentication, authorization and organizations](auth-and-organizations.md)
- [Backend image and start-up](../guides/deployment.md)
- [Interactive diagram: the life of an uploaded image](../visuals/media-lifecycle.html)
- [Glossary](../../GLOSSARY.md)
