# Geodata

Map layers, styles and sprites come from GeoServer and are prepared here before you use them in a GeoStory or event. This page shows how to connect an engine, synchronize it, and attach styles to layers.

The admin uses some labels that differ from the terms in this guide:

- An engine is shown as **Geodata Providers**.
- A store is shown as **Data Store** (**Data Stores** in lists).

## Steps

Add and publish workspaces, stores and layers in GeoServer. In Django, configure the connection to the engine and run a synchronization to import them. Do not recreate imported layer records by hand. Create styles and sprites in Django, then attach a style to a layer with a layer style assignment.

### 1. Configure the engine

Open **Geodata Providers → Geodata Providers**. An administrator normally does this once. Only a superuser can change or delete an engine.

| Field | What it means | What to enter |
|---|---|---|
| **Name** | Label used inside Django. | A recognizable, unique name such as `Production GeoServer`. |
| **Description** | Internal explanation. | Purpose, environment and ownership. |
| **Engine type** | Kind of engine. | Select **GeoServer** for this workflow. |
| **Base url** | Internal address Django uses to reach the engine. | The backend or container URL, not the one users' browsers use. |
| **Public url** | Address the web app uses. | The externally reachable GeoServer base URL. |
| **Admin username** | Account used for synchronization. | A GeoServer service or admin user. |
| **Admin password** | Password of that account. | The current secret. It is stored encrypted. |
| **API key** | Token for engines that need one. | Leave empty for a normal username and password GeoServer. |
| **Is active** | Whether Django may use this engine. | Turn on for a working engine. |
| **Is default** | The engine used when none is named. | Turn on for the intended default only. |
| **Organizations** | Limits which organizations may see the engine. | Leave empty for all organizations, or select the allowed ones. |

Keep **Base url**, **Public url** and the credentials distinct. A container hostname may work from Django but not from a user's browser.

### 2. Synchronize GeoServer

1. In GeoServer, finish creating and publishing the workspace, store and layer.
2. In the engine list, select the engine.
3. Choose the action **Sync selected providers into the local catalog** and run it.
4. Review the imported **Workspaces**, **Data Stores** and **Layers**.
5. Fix any failed sync state or engine error before you use the layer in content.

Synchronization imports the state of the engine. Run it again to pick up GeoServer changes. Layer descriptions and style relationships that you wrote in Django are kept, not replaced by text from the engine. To synchronize only some workspaces, use **Sync selected workspaces into the local catalog** in the workspace list.

#### Workspace fields

| Field | Meaning |
|---|---|
| **Geodata engine** | The engine the workspace was synchronized from. |
| **Organization** | The owning organization. It also drives GeoServer access roles. |
| **Public workspace** | Off: only the owning organization can read. On: anyone can read the layers, and only the owning organization can edit. |
| **Name** | GeoServer namespace. Unique within the engine. |
| **Description** | What the workspace is for. |

### 3. Review and configure a layer

Open **Geodata Providers → Layers** and select the synchronized layer. Adding a layer opens the **Publish Layer** form, which publishes a PostGIS table to GeoServer.

| Field | Meaning and guidance |
|---|---|
| **Name** | The engine's layer identifier. Treat it as owned by the engine. |
| **Title** | Public, human-readable label. |
| **Description content** | Rich public description written in TOSCA. |
| **Description** | Plain-text form of the rich description. |
| **Provider description** | Last text seen in GeoServer. Read-only, and it never replaces your description. |
| **Workspace** | The workspace that contains the layer. |
| **Store** | The store that backs the layer. It must belong to the workspace. |
| **Table name** | Name of the PostGIS table or view. |
| **Geometry column** | The geometry field, usually `geom`. |
| **Geometry type** | Point, line, polygon, multi-geometry or collection. |
| **Srid** | Coordinate reference ID, usually `4326`. |
| **Publishing state** | **Draft**, **Published**, **Failed** or **Unpublished**. |
| **Is public** | Allows listing and retrieval without sign-in. Needed for use in a GeoStory or event. |
| **Queryable** | Allows WMS feature queries. |
| **Opaque** | Tells WMS clients that the layer fully covers the layers below it. Turn on only when true. |
| **Published url** | The WMS or WFS address recorded after publishing. |
| **Publishing error** | The last publishing error. Fix it before you attach the layer. |

Only a layer that is **Published** and **Is public**, and not in a failed or stale sync state, can be used in a GeoStory or event.

### 4. Add a sprite when an MBStyle uses icons or patterns

Open **Geodata Providers → Sprite assets → Add**.

| Field | Meaning and guidance |
|---|---|
| **Geodata engine** | The engine the sprite is used with. |
| **Workspace** | Optional. Leave empty for a global sprite. Otherwise it must belong to the same engine. |
| **Name** | Unique within the engine and scope. |
| **Image** | Required 1x PNG sprite sheet. |
| **Sprite JSON file** | Upload the JSON index for the PNG. It fills **Index content**. |
| **Index content** | Required MapLibre sprite index. Each entry needs `width`, `height`, `x`, `y` and `pixelRatio: 1`. |
| **Image 2x** | Optional high-resolution PNG. |
| **Sprite @2x JSON file** and **@2x index content** | Required when **Image 2x** is set. Same sprite names, with `pixelRatio: 2`. |

The validation state and errors are set by the system.

### 5. Add a style

Open **Geodata Providers → Styles → Add**.

| Field | Meaning and guidance |
|---|---|
| **Geodata engine** | The target engine. |
| **Workspace** | Optional. Empty creates a global style for the engine. |
| **Name** | The GeoServer style identifier. |
| **Title** | The label editors see. |
| **Description** | The visual purpose and the intended layers. |
| **Format** | **SLD** or **MBStyle**. |
| **File name** | The uploaded file name, when style content exists locally. |
| **File content** | The SLD XML or MBStyle JSON. |
| **Sprite asset** | Optional for MBStyle, not allowed for SLD. Required when the MBStyle uses icons or patterns. |

The validation result, remote result and sync result sections are read-only. They show whether the content passed validation, whether the upload to the engine worked, and any error.

### 6. Link the style to a layer

Open the layer, then find the **Layer Style Assignments** section and select **Add another Layer Style Assignment**.

| Field | Meaning and guidance |
|---|---|
| **Style** | A valid style to apply. |
| **Role** | **Default** is used automatically. **Alternate** offers another look. |
| **Style layer ids** | For MBStyle, the ordered rule IDs of the style that draw this layer. Leave empty for SLD. |
| **Is active** | Whether the assignment is available. |

Save the layer, then check the default assignment. It becomes the automatic choice when a GeoStory scene layer is added without a pinned style.

## Rules

- GeoServer is the source of truth for workspaces, stores and layers. Synchronize them into Django first.
- Styles and sprites are managed in Django, assigned to a synchronized layer, and then chosen in GeoStory scenes. Events can use synchronized layers too, but they do not pin a style assignment.
- The sprite index rectangles must stay inside the PNG. Sprite names cannot contain `:`. The 1x and 2x indexes must have the same names and logical sizes.
- A style and its sprite must use the same engine. A workspace style may use a global sprite or a sprite of that workspace. The sprite index must contain every static icon or pattern name that the MBStyle uses.
- A layer can have only one active default assignment. An invalid style cannot be assigned. For a simple MBStyle, Django may work out the rule IDs. For a style with several sources, select the rule IDs yourself.
- An MBStyle can name its legend labels and choose the attributes a popup shows, with labels per language. Write these as `tosca:` keys in the style's `metadata`: see [Style profile 1](../../api/style-profile.md).
- The footer and the external catalog are separate from this workflow. See [Footer](footer.md) and [External data](external-data.md).

```mermaid
flowchart TD
    A[GeoServer workspace and layer] -->|synchronize| B[Django layer]
    B --- C[Layer style assignment]
    C --- D[Django style]
    D -.-> E[Optional sprite]
    B --> F[GeoStory scene layer]
    B --> G[Event layer]
```

## Troubleshooting

| Problem | Check |
|---|---|
| A layer is missing from the GeoStory or event choices. | Check that the sync finished, **Publishing state** is **Published** and **Is public** is on. |
| A style is not available. | Fix the validation errors. Check that the engine and workspace match the layer. |
| An MBStyle does not save. | Attach a compatible sprite and check every image name that the style uses. |
| A second default fails. | Change the old assignment to **Alternate** or turn off **Is active** first. |
| GeoServer changes do not appear. | Run the synchronization again and read the sync and engine error fields. |

## Related

- [Permissions](permissions.md)
- [Use a layer in a GeoStory](geostories.md#add-map-layers)
- [Use a layer in an event](events.md#add-map-layers)
- [Safe changes](safe-changes.md)
