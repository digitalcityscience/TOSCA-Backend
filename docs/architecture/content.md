# Content

The content area holds what editors write and publish for the web app: campaigns, GeoStories with map scenes, events, feedback forms and
the global footer. Rich text is stored as Editor.js documents on the feature
that owns it. Features point at map layers through link tables and refer to
each other through feature links.

## Building blocks

### How the pieces relate

```mermaid
classDiagram
    Organization "1" --> "*" Campaign
    Campaign "1" --> "*" GeoStory
    Campaign "1" --> "*" Event
    Campaign "1" --> "*" GeoFeedback
    GeoStory "1" --> "*" GeoStoryScene
    GeoStoryScene "1" --> "*" GeoStorySceneLayer
    GeoStoryScene "1" --> "0..1" GeoStorySceneSimulation
    GeoStorySceneLayer --> Layer
    EventSeries "1" --> "*" Event
    Event "*" --> "*" TaxonomyTerm : EventTerm
    TaxonomyDimension "1" --> "*" TaxonomyTerm
    Event "1" --> "0..1" EventProfile
    Event "*" --> "*" Layer : EventLayer
    GeoFeedback "*" --> "*" Layer : FeedbackLayer
    FeatureLink ..> GeoStory : links GeoStory, Event, GeoFeedback
    GeoStory ..> EditorJsDocument : content
    Event ..> EditorJsDocument : content_override
    GeoFeedback ..> EditorJsDocument : content
```

`EventProfile` stands for the three profile tables. The footer belongs to no campaign.

### Campaigns

`campaigns/models.py` defines `Campaign`. It has a status (draft, active,
archived), a visibility (public, private) and one owning organization. It is the
container for stories, events, event series and feedback. `Campaign.visibility`
is the single public/private switch for everything inside it.
`campaigns/views.py` exposes it to authenticated users only, scoped to the
caller's organization. Deleting a campaign deletes its content.

### GeoStories and scenes

`geostories/models.py`:

- `GeoStory` has a status (draft, published, archived), a hero image with
  required alt text, and an Editor.js `content` document.
- `GeoStoryScene` is a captured map state: camera (center, zoom, bearing,
  pitch, bounds), transition and order.
- `GeoStorySceneLayer` puts a catalog layer in a scene with a pinned style and a
  feature mode (all, only selected, highlight selected).
- `GeoStorySceneSimulation` shows a simulation run in a scene: chosen map
  outputs and an optional replay window.
- `GeoStoryResultPresentation` shows a simulation table output as a table,
  metric grid or chart.

The story text anchors scenes and results with `map_scene` and
`simulation_result` blocks; `GeoStory.clean()` checks each points to a scene or
presentation of that story. `geostories/scene_manifest.py` builds the MapLibre
manifest: one shared `map` block (sources, styles, sprites) and per scene the
ordered render layers and legend. `geostories/scene_editor.py` previews unsaved
scene layers in the admin.

### Events and taxonomy

`events/models.py`:

- `Event` belongs to a campaign and has a status (draft, published, cancelled),
  a location mode, an optional point, an optional series and a type.
- `EventSeries` and `EventSeriesDate` generate occurrence events from a
  recurrence rule (daily, weekly, monthly) or explicit dates
  (`events/services.py`).
- `EventType` has a profile mode. An `extension` type names a `profile_key`, and
  the event may then carry the matching profile table.
- `PublicHealthEventProfile`, `SportsEventProfile` and `CultureEventProfile`
  extend an event; the key must match the event type.
- `TaxonomyDimension` (single or multiple selection) holds `TaxonomyTerm` rows,
  which can nest. A dimension with a `profile_key` applies only to events of
  that profile. `EventTerm` assigns terms to events.

Rich content: an event uses `content_override` if it is set, otherwise the
`default_content` of its series (`Event.effective_content`). Publishing needs a
summary and at least one provider contact (`validate_publish_requirements`).

### Rich content

`core/editorjs.py` validates and normalizes Editor.js documents. It allows
`paragraph`, `header`, `list`, `quote`, `delimiter`, `code`, `image`,
`map_scene` and `simulation_result` blocks, sanitizes inline HTML and checks
image references.

The `geocontext` app has no models. It provides the Editor.js admin widget
(`geocontext/widgets.py`), the vendored editor assets and the authenticated
upload and media-library endpoints (`geocontext/views.py`), which are throttled.
Uploads go to the private storage alias; the media lifecycle moves them to the
public alias when the owning content is published in a public campaign.
`content_preflight` is a read-only command that validates stored documents.
The same document type backs `GeoStory.content`, `Event.content_override`,
`EventSeries.default_content` and `GeoFeedback.content`.

### Footer

`footer/models.py`: `Footer` with `FooterLogo` and `FooterDocument` rows.
`publish_footer` (`footer/services.py`) stores a JSON snapshot with a new
`publication_version` and makes that footer the only published one. The public
endpoints serve the snapshot with an `ETag` and answer `304` when unchanged.

### Feedback

> Note: feedback is under development. Its API is not part of the documented contract.

`feedback/models.py`: `GeoFeedback` has a status (draft, published, closed),
content, and switches for ratings, a form (`formbuilder.CustomForm`) and
drawings. `FeedbackLayer` attaches public, published layers. `FeedbackSubmission`
stores a rating, form data and a geometry. Any caller may submit through the `submit`
action to feedback that caller can read; the action does not check the feedback
status itself. Changing feedback needs a staff account with a role in the owning
organization.

### Linking to layers and other features

`EventLayer`, `FeedbackLayer` and `GeoStorySceneLayer` link features to
`geodata_providers.Layer`.

`featurelinks/models.py` adds `FeatureLink`, a link (kind `direct`, `read_more`
or `action`) from one `GeoStory`, `Event` or `GeoFeedback` to another. A link
belongs to a campaign and joins its source and target through generic foreign
keys. `save` runs `full_clean`, which rejects other types, self-links, missing
objects and links across campaigns. A link is unique per source and target.
Links are managed in the Django admin and have no endpoint of their own. GeoStory
detail and event detail responses list the item's outgoing links as
`feature_links`.

## How it works

### Publishing

- GeoStory: public readers see stories with status `published` in a public
  campaign (`GeoStoryQuerySet.published`).
- Event and feedback: public readers see status `published`, own visibility
  `public` and a public campaign (`published_public` on `EventQuerySet` and
  `GeoFeedbackQuerySet`). The event `visibility` field defaults to `public`,
  is read-only in the API and editable in the Django admin. It is marked
  deprecated in the code but still filters. `Event.effective_visibility` is
  the campaign's visibility and is returned only for display. Feedback
  `visibility` is a normal writable field.
- GeoStories have no visibility field of their own; only status and campaign
  count.
- Organization members can also read all content of their own organization by
  id; exempt roles can read everything. The event list returns only status
  `published` for every caller unless the `status` parameter asks otherwise. Non-public content of other organizations returns `404`.
- Event series are visible when they contain a public published event.
- Scene layers that are no longer public and published are skipped on read.
- Footer: only the published snapshot is public.

## Related

- API: [GeoStories](../api/geostories.md),
  [Events](../api/events.md),
  [event profile filters](../api/event-filters.md),
  [footer](../api/footer.md),
  [simulation results in stories](../api/geostories-simulation-results.md)
- [Geodata](geodata.md), [Media storage](media-storage.md)
- [Glossary](../../GLOSSARY.md)
- Guides: [campaigns](../guides/user-guide/campaigns.md),
  [GeoStories](../guides/user-guide/geostories.md),
  [events](../guides/user-guide/events.md),
  [event taxonomy](../guides/user-guide/event-taxonomy.md),
  [content editor](../guides/user-guide/content-editor.md),
  [footer](../guides/user-guide/footer.md),
  [publishing](../guides/user-guide/publishing.md),
  [GeoStory authoring](../guides/geostory-authoring/geostory-authoring.md)
- Interactive diagrams: [publishing and visibility](../visuals/publishing-visibility.html),
  [GeoStory scenes](../visuals/geostory-scenes.html)
