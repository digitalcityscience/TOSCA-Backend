# Events API

Read and write events and event series, and serve them as lists, map data and polygon queries. Events are dated happenings in a campaign, described in the [glossary](../../GLOSSARY.md).

Field-level reference: the `events`, `event-series`, `event-types` and `event-taxonomy` sections of the API reference at `/api/v1/docs/` (Swagger UI) or `/api/v1/redoc/`. Every query parameter, field, enumeration, example and error code is described there.

## Authentication

Reading is public. Writing needs a Keycloak Bearer token.

| Endpoint | Anonymous | Token |
|---|---|---|
| `GET` on events, event series, `event-types`, `event-taxonomy`; `POST /api/v1/events/within/` | Yes | Optional |
| `POST`, `PUT`, `PATCH`, `DELETE` on `/api/v1/events/`; `POST`, `PUT`, `PATCH` on `/api/v1/event-series/` | No | Required |

An event write needs a role in the organization that owns the campaign, at writer level or higher. A series write needs any role in that organization. The campaign in the payload must belong to the caller's organization. Platform-exempt callers (role `DJANGO_SUPERADMIN`) are not restricted to one organization. See [Authentication and organizations](../architecture/auth-and-organizations.md).

## Endpoints

All paths are under `/api/v1`. IDs are UUID strings, except `organizer`, a numeric user id. GeoJSON coordinates are `[longitude, latitude]` in SRID 4326.

| Method and path | Purpose |
|---|---|
| `GET /api/v1/events/` | Cursor-paginated list ordered by `start_datetime`. |
| `GET /api/v1/events/map/` | Map response with a spatial and an online bucket. |
| `POST /api/v1/events/within/` | Events inside a polygon, as GeoJSON. |
| `GET /api/v1/events/{event_id}/` | Event detail. |
| `POST /api/v1/events/` | Create an event. |
| `PUT`, `PATCH /api/v1/events/{event_id}/` | Update an event. |
| `DELETE /api/v1/events/{event_id}/` | Delete an event (`204`). |
| `POST /api/v1/event-series/preview/` | Show the occurrences a series payload would create. |
| `POST /api/v1/event-series/` | Create a series and its events. |
| `GET /api/v1/event-series/{series_id}/` | Series with its occurrences. |
| `PUT`, `PATCH /api/v1/event-series/{series_id}/` | Update a series and re-apply its template. |
| `GET /api/v1/event-types/` | Active event types ordered by label, as a plain array. |
| `GET /api/v1/event-taxonomy/` | Active taxonomy dimensions with their terms, for one profile. |

## Rules

### Who sees which events

| Caller | Sees |
|---|---|
| Anonymous, or signed in without an organization | Events with `status=published` and `visibility=public` in a campaign whose visibility is public. |
| Signed in with an organization | The same, plus all events of campaigns of their own organization, in any status. |
| Platform-exempt | All events. |

Every read endpoint applies this scope: list, map, detail, `within` and series. An event outside the scope returns `404`, so a UUID reveals nothing. A series is visible to the first two groups when it has a published, public event.

The list defaults to `status=published` for every caller, so an organization member must send `status=draft` or `status=cancelled` to list those. Callers without organization scope are always forced to `status=published` and `visibility=public`, whatever the query string says.

`visibility` on an event is deprecated and read-only: the API ignores it on write, and a new event gets `public`. Editors can still change it in the Django admin, and an event whose stored `visibility` is `private` stays hidden from the first two rows. `visibility` still works as a filter. `effective_visibility` in responses is the campaign's visibility, for display.

### Location modes

| Mode | `location` | Online access |
|---|---|---|
| `physical` | Required | Not required |
| `online` | Must be `null` | `online_url` or `online_platform` required |
| `hybrid` | Required | `online_url` or `online_platform` required |
| `by_arrangement` | Must be `null` | Optional; use `access_notes` for the flow |
| `home_visit` | Must be `null` | Optional; use `access_notes` for the served area |

`start_datetime` and `end_datetime` are required in every mode. `end_datetime` must not be before `start_datetime`.

### Publishing and writing

- Publishing (`status=published`) needs a `summary` and at least one of `provider_phone`, `provider_email`, `provider_social`, `provider_url`. The rules apply only when the status is `published`; drafts may lack them. The contact error is keyed `provider_phone`. `status` defaults to `draft`.
- `language_note` is allowed only when `language` contains `other`.
- `layers` takes layer UUIDs; list order becomes `display_order`, and each layer must be public and published.
- `content_override` is an Editor.js document, or `null` to inherit the series content. `content` in responses is the effective document and `content_source` says where it came from. Block types follow [GeoStories API](geostories.md).
- Responses of `POST`, `PUT` and `PATCH` carry the writable fields without `taxonomy_assignments`, `layers` and `profile`. Read the event again for those.

### Event series

A series is a recurrence definition plus an event template. Saving it creates real events, the occurrences, each linked to the series with an `occurrence_index`.

- `manual_batch` series list their dates in `explicit_dates` (required, unique). `recurring` series generate dates from the recurrence fields, and `explicit_dates` is not allowed. A definition with no occurrences is rejected.
- `campaign` and `event_type` cannot change once occurrences exist.
- `PATCH` re-applies the template to future occurrences that are not exceptions. `preview` validates like create and saves nothing.
- Editing a series-bound event so that it differs from the template sets `is_exception=true` and stores the former start in `original_start_datetime`.
- The event detail has a `series` block: position, size, `is_exception`, and `previous_occurrence` and `next_occurrence` (`null` at the ends). `series` is `null` for a standalone event.
- `GET /api/v1/event-series/{series_id}/` returns `409` when the series has no usable base occurrence to take taxonomy from.

### Profiles and taxonomy

- `profile_key` is the key of the event's event type, or `""` when the type has none. The API reads and writes one typed `profile` block, for `public_health`. `profile` is `null` otherwise. A `profile` payload for any other event type is a `400`. Culture and sports profiles exist in the data model but are not exposed in the API.
- `taxonomy_assignments` is a list of `{dimension_id, term_ids[]}`. A dimension may appear once, may be global (empty `profile_key`) or belong to the event type's own profile, mode `single` allows one term, and inactive dimensions and terms are rejected. On `PATCH`, an omitted list leaves assignments unchanged and an empty list clears them.
- Lists, map items and `within` features carry a compact form (codes and labels). Detail carries the full form with ids.
- The `public_health` profile has the seeded dimensions `field_of_action`, `format_ph`, `organization_type`, `age_group`, `audience_spec`, `cost_category`, `accessibility` and `further_info`. `organization_type` has two term levels linked by `parent_id`.
- Resolve ids with `GET /api/v1/campaigns/{campaign_id}/`, `GET /api/v1/event-types/`, and for `feature_links` by `target_type`: `geostory` at `/api/v1/stories/{id}/`, `event` at `/api/v1/events/{id}/`, `geofeedback` at `/api/v1/feedback/{id}/`. Layers are described in the [Catalog API](catalog.md).

### Filtering

`GET /api/v1/events/` and `GET /api/v1/events/map/` accept the same query parameters, and `POST /api/v1/events/within/` accepts them as body fields (no `bbox`): `campaign_id`, `event_type_id`, `profile_key`, `dimension_id`, `dimension_code`, `term_id`, `term_code`, `include_past`, `start_after`, `start_before`, `status`, `visibility`. The map also takes `bbox`; the list ignores it.

- All given filters combine with AND. `include_past=false` (the default) and `start_after` both apply, so the later bound wins.
- Each taxonomy filter takes one value. `dimension_*` matches events with any term of that dimension; `term_*` matches events with that term. Use codes for stability: codes are identical across installations, ids are not.
- `profile_key=` with an empty value selects events whose type has no profile, or that have no event type. Omit the parameter for no profile filter.
- `GET /api/v1/event-taxonomy/?profile_key=...` returns global dimensions plus those of that profile. An unknown `profile_key` is not an error.

### Map and polygon queries

- The map response is `{spatial_events, online_events}`. `spatial_events` is a GeoJSON `FeatureCollection` of `physical` and `hybrid` events that have a location; with `bbox`, only features inside the box. `online_events` is a plain array of `online`, `by_arrangement` and `home_visit` events, which `bbox` never removes.
- `within` takes a Polygon or MultiPolygon and returns a `FeatureCollection`. Events with `online`, `by_arrangement` or `home_visit` modes match every polygon and come back as features with `geometry: null`.
- Neither is paginated. Both are ordered by `start_datetime`.

### Pagination

The list is cursor paginated: page size `20`, ordered by `start_datetime`, no `count`. Pass the `cursor` from the `next` or `previous` URL. The page size cannot be changed.

## Errors

General shapes are in [getting started](getting-started.md#errors). Specific to events:

| Status | When | Body |
|---|---|---|
| `400` | Invalid filter, `bbox`, payload or a rule above. | Field name to list of messages; cross-field rules under `non_field_errors`. |
| `403` | The token lacks the role, or `campaign` belongs to another organization. | `{"detail": "..."}` |
| `404` | The event or series does not exist or is outside the caller's scope. | `{"detail": "..."}` |
| `409` | Series detail without a usable base occurrence. | `{"detail": "..."}` |

## Related

- [GeoStories API](geostories.md): Editor.js content and layer summaries.
- [Catalog API](catalog.md)
- [Content architecture](../architecture/content.md)
- [Glossary](../../GLOSSARY.md)
