# GeoStories

A GeoStory combines rich content with map scenes. This page is the short task reference. For a walkthrough with screenshots, see [GeoStory authoring](../geostory-authoring/geostory-authoring.md).

Before you start, you need a campaign, an author account and the layers you plan to use. Layers must be synchronized from GeoServer and be **Published** and **Is public**. If the story needs a particular look, create and assign the style first. See [Geodata](geodata.md).

## Steps

### Create a story

1. Open **GeoStories → GeoStories → Add GeoStory**.
2. Fill in the fields in the table below.
3. Keep **Status** on **Draft** while you edit.
4. Save with **Save and continue editing**. You cannot add scenes before the first save.
5. Add scenes and their layers. See [Add map layers](#add-map-layers).
6. Reopen the story and check the content.
7. Set **Status** to **Published** only when the campaign and media visibility are correct.

### Fields

| Field | Meaning | How to fill it |
|---|---|---|
| **Title** | Public headline. | Use a short, specific title. HTML is sanitized. |
| **Summary** | Short introduction for lists and previews. | Explain the story in one or two sentences. |
| **About the Author/Transparency (Public)** | Public context about the author and viewpoint. | State relevant occupation, location and perspective. Do not add private contact details. |
| **Content** | The story body, written in [Editor.js](content-editor.md). | Use headings, paragraphs, images and links. Add **Map scene** blocks to switch the map. |
| **Hero image** | Main image for cards and the story header. | Upload an image you may publish. |
| **Hero image alt** | Description of the hero image for people who cannot see it. | Required when there is a hero image. Describe what the image shows, not the file name. |
| **Status** | Lifecycle. | **Draft** hides unfinished work. **Published** makes it eligible to be public. **Archived** retires it. |
| **Campaign** | Owning campaign. | Select the campaign the story belongs to. |
| **Author** | The responsible user. | Select the author. |

The ID, storage alias and timestamps are set by the system.

### Add map layers

A story shows its layers through scenes. A scene saves a map state: layers, styles, camera and transition. The reader switches scenes while scrolling.

1. In the **Map scenes** section, select **Add scene**.
2. Enter a **Title** and a unique **Order**. The scene with the lowest order is the opening scene.
3. In **GeoStory Scene Layers**, select **Add another GeoStory Scene Layer** and choose a **Layer**.
4. Leave **Style** on the default, or choose an assignment to pin a specific style. The assignment must belong to the selected layer.
5. Set **Stack order (0 = bottom)** and **Opacity**. Higher stack numbers draw on top.
6. Select **Capture view** to save the camera, then **Save**.
7. In **Content**, insert a **Map scene** block where the map should switch to this scene.

Removing a layer from a scene removes only that relationship, not the layer. If the layer or style you need is missing, fix the source in [Geodata](geodata.md). Do not create a substitute in the story.

The illustrated guide explains camera, transitions, feature selection and simulation scenes. See [GeoStory authoring](../geostory-authoring/geostory-authoring.md).

## Rules

- A story is public only when its **Status** is **Published** and its campaign is **Public**. See [Publishing](publishing.md).
- A scene layer must be **Published**, **Is public** and synchronized with its engine.
- A scene can use the same layer again only with a different style assignment.
- The first scene by order is shown before the first **Map scene** block. Every other scene appears only at its block, and each scene can have at most one block.
- A scene that a **Map scene** block uses cannot be deleted. Remove the block and save the story first.
- Scene order, stack order and block order are three separate things. Changing one does not change the others.
- Each simulation scene stack order must differ from the stack orders of the scene's layers.
- Check these before you publish:
  - Content blocks and links work.
  - The hero image has useful alternative text.
  - The campaign is the intended visibility boundary.
  - Every layer loads with the intended style.
  - The layer order is right, especially when opaque polygons or rasters could cover other layers.

## Troubleshooting

| Problem | Check |
|---|---|
| **Add scene** is missing. | Save the story first. |
| A scene layer cannot be saved. | Check that the layer is published, public and synchronized, and that the style is valid. |
| A later scene never appears. | Its **Story placement** says **Not anchored — never shown**. Add a **Map scene** block for it. |
| The story is published but not public. | The campaign must be **Public**. See [Publishing](publishing.md). |
| A scene cannot be deleted. | Remove its **Map scene** block and save the story. |

## Related

- [GeoStory authoring](../geostory-authoring/geostory-authoring.md)
- [Campaigns](campaigns.md)
- [Geodata](geodata.md)
- [Publishing](publishing.md)
- [Events](events.md)
- [Rich content editor](content-editor.md)
