# Style profile 1

The `tosca:` metadata keys that TOSCA adds to map styles: who writes each key, who reads it and what it means.

## Principles

1. **The style specification first.** A style is a Mapbox Style (MBStyle) document. TOSCA adds nothing outside `metadata`, the specification's own place for custom properties, so every style stays valid for any renderer.
2. **One prefix.** Every TOSCA key starts with `tosca:`. Other keys in `metadata` pass through untouched.
3. **Optional.** A style without any `tosca:` key works. Each key only improves the legend or the popup.
4. **Two levels.** A key belongs either to the style document (`metadata` at the top) or to one style layer (`metadata` inside an entry of `layers`).

## Keys a style author writes

A style author writes these into the MBStyle JSON that is saved as a style in the Django admin.

| Key | Level | Type | Meaning |
|---|---|---|---|
| `tosca:attributes` | Document | Array of attribute definitions | The attributes a popup shows for features drawn with this style, and their labels |
| `tosca:legend-label` | Layer | String | The label of this style layer in the legend |

### Attribute definition

| Field | Type | Required | Meaning |
|---|---|---|---|
| `name` | String | Yes | The exact property name of the feature |
| `labels` | Object: language code to string | No | The label per language, for example `en`, `de`, `tr` |
| `description` | Object: language code to string | No | A short explanation shown with the row |
| `nullLabel` | Object: language code to string | No | Text to show when the feature has no value for this property |

```json
{
  "version": 8,
  "metadata": {
    "tosca:attributes": [
      { "name": "name", "labels": { "en": "Name", "de": "Name" } },
      {
        "name": "noise_db",
        "labels": { "en": "Noise level (dB)", "de": "Lärmpegel (dB)" },
        "nullLabel": { "en": "Not measured", "de": "Nicht gemessen" }
      }
    ]
  },
  "layers": [
    {
      "id": "noise-fill",
      "type": "fill",
      "metadata": { "tosca:legend-label": "Road noise" },
      "paint": { "fill-color": "#d95f0e" }
    }
  ]
}
```

## Keys the backend adds

The backend adds these to every render layer it returns in a layer group manifest (`GET /api/v1/catalog/providers/{provider_id}/workspaces/{workspace}/groups/{group}`) and in the `render_layers` of a GeoStory scene. A style author does not write them; a value written by hand is overwritten.

| Key | In | Value | Meaning |
|---|---|---|---|
| `tosca:member-id` | Groups, scenes | Id of the group member, or of the scene layer | Which entry of `members` (or which scene layer) this render layer belongs to |
| `tosca:style-id` | Groups, scenes | Id of the style | The style the render layer was copied from; the key to `styles` and from there to its sprite |
| `tosca:scene-layer-id` | Scenes | Id of the scene layer | The same value as `tosca:member-id` |
| `tosca:layer-id` | Scenes | Id of the layer | The catalog layer that is drawn |
| `tosca:role` | Scenes | `highlight` | Marks an overlay that highlights selected features; it carries no `tosca:style-id` |

Styles that the backend generates for simulation outputs carry `tosca:legend-label` with the output's title.

## Rules

- **Author keys survive.** When the backend copies a style layer into a group or scene, it keeps the layer's own `metadata` and adds its keys on top. `tosca:legend-label` therefore reaches the web app unchanged.
- **Render layer ids.** A raster render layer is named `member-<member id>` in a group and `scene-layer-<scene layer id>` in a scene. In a scene, a vector render layer is named `scene-layer-<scene layer id>/<style layer id>`.
- **Legend label.** The web app takes the first non-empty of `tosca:legend-label`, `legend-label` and `title` from the layer's `metadata`. Without any, it shows the layer id with `-` and `_` replaced by spaces.
- **Popup attributes.**
  - An attribute list on the style in a manifest takes precedence over `tosca:attributes` in the style document, even when that list is empty.
  - The popup shows the listed attributes in the listed order. For a group, the lists of its members are joined in member order.
  - A label resolves by the current locale, then its base language, then `en`, then the attribute name.
  - A feature without a value for an attribute gets no row, unless the definition has a `nullLabel`. Zero and `false` count as values.
  - When no style involved defines a list, the popup shows every property of the feature.
- **Warnings, never rejection.** The backend stores and serves these keys as written. A style that breaks the profile is still valid and still saved. Saving a style in the Django admin lists the problems in one warning message; the GeoServer sync logs them at warning level. The web app ignores a `tosca:attributes` value that is not an array of objects with a string `name`. The warnings cover a wrong type or an empty value, an unknown `tosca:` key, a backend-set key written by hand and a duplicate attribute `name`.
- **SLD.** The profile applies to MBStyle only. An SLD style has no `metadata`.

## Related

- [Catalog API](catalog.md): group manifests and style documents
- [GeoStories API](geostories.md): `render_layers` of a scene
- [Geodata architecture](../architecture/geodata.md)
- [Geodata in the editor guide](../guides/user-guide/geodata.md): saving a style
- [Simulation profile 1](geosimulations-profile.md): the same approach for process descriptions
- `tosca_api/apps/geodata_providers/schemas/style-profile-1.schema.json`: the JSON Schema of this profile
- [Glossary](../../GLOSSARY.md)
