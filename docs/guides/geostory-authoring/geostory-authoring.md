# GeoStory authoring

This illustrated walkthrough shows how to create a GeoStory with text, map scenes and layers in the Django admin.

For the short task reference, see [GeoStories](../user-guide/geostories.md). This guide does not repeat the rules for [publishing](../user-guide/publishing.md), [permissions](../user-guide/permissions.md) or the [rich content editor](../user-guide/content-editor.md). Follow those pages for the rules.

This guide follows the installed TOSCA editor. Story and scene screenshots use the demonstration story **“Pellentesque ac leo nisl. Vivamus”**, including its **“scene 1-1”** view, with some unsaved form examples. The map screenshots show the working basemap beneath the story's thematic layers. Names, available layers, and style choices depend on your installation and permissions. The screenshots show both light and dark admin appearances; the controls are the same.

## Contents

1. [Understand the parts of a GeoStory](#1-understand-the-parts-of-a-geostory)
2. [Create the story and fill in its sections](#2-create-the-story-and-fill-in-its-sections)
3. [Write with Editor.js](#3-write-with-editorjs)
4. [Create and frame a map scene](#4-create-and-frame-a-map-scene)
5. [Add layers and change their order](#5-add-layers-and-change-their-order)
6. [Choose and prepare styles](#6-choose-and-prepare-styles)
7. [Show or highlight selected features](#7-show-or-highlight-selected-features)
8. [Place scene changes in the story](#8-place-scene-changes-in-the-story)
9. [Add simulation maps and results](#9-add-simulation-maps-and-results)
10. [A complete example](#10-a-complete-example)
11. [Review, publish, and maintain](#11-review-publish-and-maintain)
12. [Troubleshooting](#12-troubleshooting)

## 1. Understand the parts of a GeoStory

A GeoStory connects a written narrative with changing map views. Build it from these parts:

| Part | Purpose | Where to edit it |
| --- | --- | --- |
| Story details | Identify the story, its campaign, author, and publication status | Top of the GeoStory form |
| Story content | Tell the story using text, headings, images, and other blocks | **Story → Content** |
| Hero image | Give the story a cover image | **Hero image** |
| Map scene | Save a particular combination of layers, styles, camera, and transition | **Map scenes → Add scene** or a scene title |
| Scene layer | Include one catalog layer with a chosen style, opacity, and stack position | Inside a scene |
| Map scene block | Mark the narrative position where the reader should switch to a saved scene | Inside Editor.js |
| Simulation result view | Present a published structured output as a table, metric grid, or chart | **Simulation results**; then insert its editor block |

**Recommended workflow:** create and save a draft → create scenes and their layers → write the narrative and insert scene blocks → add images and optional simulation results → review in the web app → publish.

There are three different orders. **Scene Order** sorts scenes and determines the initial scene. **Stack order** controls which map layers cover others. **Editor.js block order** determines where the narrative triggers each scene change. Changing one does not replace the others.

## 2. Create the story and fill in its sections

Open **Admin → GeoStories → Add GeoStory**. For an existing story, open **GeoStories** and click its title. The list supports search and filters for status, creation date, and campaign.

![Story details and author transparency fields](images/01-story-details.jpg)

*Figure 1. The upper story form contains the story identity and public author information.*

### Story details

| Field | Why it matters | How to fill it in |
| --- | --- | --- |
| **Title** | Gives readers a clear subject | Use a specific title, such as “Access to pharmacies across Hamburg.” |
| **Summary** | Introduces the question and main takeaway | Write a short description of what the reader will learn. Put the full explanation in Story content. |
| **Status** | Controls the story's publication state | Start with **Draft**. Use **Published** after review; **Archived** for a story withdrawn from current publication. A published story is public only when its campaign is also public. See [Publishing](../user-guide/publishing.md). |
| **Campaign** | Places the story in its campaign and organizational context | Select the relevant campaign. Available choices depend on access. |
| **Author** | Attributes the story to an account | Select the responsible author. This is separate from the public transparency statement below. |

### About the author

**About the Author/Transparency (Public)** is a reader-facing explanation of the author's perspective. Describe your role, connection to the place, relevant interests, and the background of the narrative. For example: “I work in neighborhood planning and use public service-location data to discuss access.” Include information you intend to make public.

### Story

**Content** is the main narrative. It uses Editor.js: each paragraph, heading, image, or map anchor is a separate block. Use ordinary text blocks for explanations and custom map blocks to connect the text to saved scenes. Section 3 describes the available tools.

### Hero image

Choose a cover image with **Choose File**, and write **Hero image alt** as a concise description of what the image shows. This supports readers who cannot see the image. A hero image is separate from images inserted into the story body.

For an existing image, **Change** selects a replacement. **Clear** removes the current hero image when the form is saved. Check the preview after saving. The storage-path/API note displayed in this section is implementation information; authors do not need to enter a URL there.

### Map scenes and Simulation results

These sections list the saved components that the story can reference. **Save the story first** to enable their Add actions. Use **Save and continue editing** for the first save so you remain in the story form.

![Hero image, map scenes, result views, and save actions](images/02-scenes-and-results.jpg)

*Figure 2. The scene collection shows order, layer count, camera mode, and whether each scene is placed in the story.*

### Save buttons

| Button | Use it when |
| --- | --- |
| **Save** | You have finished the current form. Saving a scene normally returns to its story. |
| **Save and continue editing** | You want to save progress and stay on the current editing page. |
| **Save and add another** | You want to save this item and start a new item of the same type. |

Save story text before leaving the story form to add or edit a scene. Story edits and scene edits are saved on separate pages. Opening **Add scene** does not save unfinished story changes.

## 3. Write with Editor.js

### Add and edit blocks

Click **Write content…** or an existing block to focus the editor. Use the **+** control beside a block to open the insertion menu. Type into its **Filter** box to find a tool; the menu also scrolls to reveal more tools. Enter creates a new text block in ordinary paragraph editing.

![Editor.js insertion menu with text, headings, lists, and quote](images/07-editor-block-menu.jpg)

*Figure 3. The insertion menu. Scroll inside this menu to reach the remaining tools.*

![Additional Editor.js insertion tools](images/08-editor-block-menu-more.jpg)

*Figure 4. Additional tools include images and the TOSCA-specific scene/result blocks.*

### Installed block types

The following tools were present in this installation. Editor.js supports plugins, but additional block types are not automatically available here.

| Tool | Why and when to use it | How and available controls |
| --- | --- | --- |
| **Text** | Explain the evidence, context, and interpretation | Type a paragraph. Select text to expose the inline formatting toolbar. Use the controls offered for that selection, including emphasis and links where available. |
| **Heading** | Divide the narrative into readable sections | Enter a heading and open its block settings to choose **Heading 1, 2, 3, or 4**. Prefer a consistent hierarchy; Heading 2 is a useful starting level beneath the story title. |
| **Unordered List** | Present related points without implying a sequence | Enter bullet items. Enter adds an item; use list indentation controls/keyboard behavior to structure nested items where needed. |
| **Ordered List** | Explain a sequence or ranked steps | Enter numbered items. Keep numbering for steps where order matters. Open the list settings for the options supplied by the tool. |
| **Checklist** | Appears in the menu, but cannot be saved | Do not use it. The story is rejected on save because only ordered and unordered lists are accepted. Use an unordered list instead. |
| **Quote** | Attribute a statement or distinguish a quoted perspective | Enter the quotation and its caption/attribution. Use quote settings for the alignment options offered by the tool. |
| **Delimiter** | Mark a substantial break in the narrative | Insert a visual separator between sections. It contains no map configuration. |
| **Code** | Display literal code or technical examples | Enter plain code in the code block. It is for display, not for running scripts. |
| **Image** | Show photographs, diagrams, or other narrative illustrations | Insert an image using the tool, or use **Insert image from library** above the editor. Add a meaningful caption: an image without a caption is rejected on save, and the caption also serves as its alternative text. Image settings include **With border**, **Stretch image**, and **With background**. |
| **Map scene** | Switch the accompanying map at this narrative position | Select one of this story's saved scenes. **Open scene** opens its configuration. This block references a scene; it does not create its layers. |
| **Simulation result** | Place a saved result table, metric grid, or chart in the narrative | Create and save a result view first, then select it in this block. This presents structured data, separately from map replay. |

**For sources:** use linked text and explanatory paragraphs or captions. The inspected insertion menu does not contain a dedicated Table, Embed, or Footnote tool. For structured simulation tables, use **Simulation result** with a Table view.

### Reorder, convert, or remove blocks

Click a block, then open the small **six-dot settings control** beside it. The inspected heading menu contains heading levels, **Convert to**, **Move up**, **Delete**, and **Move down**. Use Move up/down to change the narrative sequence. If a conversion is offered, review the content afterward because different block types store different information.

![Heading block settings](images/11-block-settings.jpg)

*Figure 5. Heading settings and block actions. Menus may require scrolling to show all actions.*

Moving a **Map scene** block moves the narrative trigger for that scene. Deleting the block removes that trigger; it does not delete the saved scene. Save the story after changing blocks.

### Image presentation settings

Click the image/caption, then its six-dot settings control. **With border** adds a frame, **Stretch image** requests a wider presentation, and **With background** adds a backing area. Toggle only what helps the image read clearly, and check the story in the web app because its layout determines the final appearance. The same menu has Move up, Delete, and Move down.

![Image presentation settings](images/16-image-settings.jpg)

*Image settings in the installed editor: border, stretch, and background, followed by the standard block actions.*

The editor has its own scroll area on long stories. If the body appears to stop partway through, scroll within the white editor area; scroll outside it to reach Hero image and Map scenes.

## 4. Create and frame a map scene

From a saved story, go to **Map scenes → Add scene**. The story is preselected and a new scene receives an order after the existing scenes. Open an existing scene by clicking its title.

![Scene identity, camera, and transition form](images/03-scene-camera.jpg)

*Figure 6. A scene has its own identity, camera fields, transition, and layer collection.*

### Scene identity

| Field | Why it matters | How to use it |
| --- | --- | --- |
| **Geostory** | Associates the scene with its parent story | Keep the intended story selected. |
| **Story** | Provides navigation back to the narrative | Use **Back to “…”** after saving your scene work. |
| **Title** | Makes scenes easy to identify in the authoring interface | Use names such as “Overview,” “Harbour detail,” or “Selected neighborhoods.” |
| **Caption** | Stores explanatory text for the scene | Add a short explanation of the view. Put essential interpretation in the story as well. How the caption is shown depends on the web app. |
| **Order** | Sorts the scene collection; the first scene is the initial view | Use a value that is unique within the story, for example 0, 10, 20, leaving room for additions. The admin rejects a duplicate order. |

### Set the camera visually

1. Add the scene's layers first, following section 5.
2. In the map preview, use **Fit to layers** to find their extent.
3. Pan and zoom to the area you want readers to see. Use the map's zoom and rotation controls as needed.
4. Press **Capture view** to write the current view into the camera fields.
5. Check the fields, choose a transition, and **Save** the scene.

**Capture view and Save are separate actions.** Merely moving the preview map does not persist a camera. Capturing fills the form; saving persists it.

| Camera field/control | Meaning and use |
| --- | --- |
| **Center lng / Center lat** | Geographic center in longitude and latitude. For Hamburg, longitude is around 10 and latitude around 53.5; take care not to swap them. |
| **Zoom** | Higher values show a smaller area with more detail. Capture from the preview to avoid guessing. |
| **Bearing** | Map rotation in degrees. Use 0 for a north-up view unless rotation helps the story. |
| **Pitch** | Map tilt. Use 0 for an overhead map unless a tilted view is useful. |
| **Bounds** | Captured viewport as `[west, south, east, north]` in EPSG:4326. Leave capture to populate it during normal authoring. |
| **Fit to layers** | Frames the preview around the scene's layers. Capture afterward if you want to save that particular framing. |
| **Clear camera** | Clears the explicit camera so the scene can fit to its layers. Save the cleared form to persist this choice. |

Leave the center empty for the automatic **Fit to layers** mode described by the form. For a precise location, capture an explicit view. When entering coordinates manually, fill both center coordinates together and review the resulting preview.

![Working basemap with selected statistical areas, scene controls, and legend](images/05-map-preview.jpg)

*Map preview. The saved “scene 1-1” view displays selected statistical areas over the working basemap. Check the geographic context, thematic colors, legend, and camera before saving.*

### Choose a transition

| Option | Intended effect | Appropriate use |
| --- | --- | --- |
| **Fly** | Animated travel between views | Orient the reader when moving between areas or zoom levels. |
| **Ease** | Smooth camera change | Make a gentler change between nearby views. |
| **Jump** | Immediate change | Switch directly when animation is unnecessary. |
| **Duration ms** | Animation duration in milliseconds | 1500 means 1.5 seconds. Keep movement short enough that it does not delay reading. |

These settings describe the saved scene transition; check their actual behavior in the web app.

## 5. Add layers and change their order

In **GEOSTORY SCENE LAYERS**, click **Add another GeoStory Scene Layer**. Open **Layer**, search/select the catalog layer, and wait for the associated style choices and preview to refresh.

![Layer choice, style, stack order, opacity, and render rules](images/04-layer-controls.jpg)

*Figure 7. Each scene layer has its own style and drawing settings.*

1. Select the layer in **Layer**. The scene uses individual catalog layers.
2. Choose **Style**. If left on the default-selection option, the layer's active default assignment is used when validated and saved.
3. Set **Stack order (0 = bottom)**.
4. Set **Opacity** between 0 and 1: 1 is fully opaque, 0.5 is partly transparent, and 0 is invisible.
5. Usually leave **Render layer ids** as `[]`; section 6 explains the advanced use.
6. For compatible vector styles, optionally select features as described in section 7.
7. Repeat for additional layers, inspect the preview/legend, and save the scene.

A layer must be published, public and synchronized to be used in a scene. A catalog administrator may need to prepare the layer before an author can use it. See [Geodata](../user-guide/geodata.md).

### Change drawing order

Higher stack numbers draw above lower numbers. For example:

| Layer | Stack order | Reason |
| --- | --- | --- |
| Area polygons | 0 | Provide a background for the thematic information. |
| Routes or boundaries | 10 | Remain visible above the area fill. |
| Pharmacies or other point locations | 20 | Keep points visible above polygons and lines. |

To move points above polygons, change the points' stack order to a higher value and save. Reordering the scene list or Editor.js paragraphs will not change the map stack. Give different rows distinct stack values for predictable authoring. A simulation group **cannot share a stack position** with a catalog layer.

Opacity affects only that scene layer. Reducing a polygon layer's opacity can reveal context underneath without changing the shared style definition.

### Remove a scene layer

For a saved row, check **Delete** and save the scene. For a newly added, unsaved row, use **Remove**. This removes the scene's assignment, rather than requiring deletion of the underlying catalog layer.

## 6. Choose and prepare styles

### Select a style for one scene

Use the **Style** dropdown in the scene layer row. The choices are style assignments attached to that layer, not every style in the system. A saved scene pins an assignment: choosing another layer default later does not automatically change that scene to a different assignment. Editing the underlying shared style content can still affect every place using it.

| Layer/style combination | Rendering and authoring implications |
| --- | --- |
| Vector data + **MBStyle** | Client-rendered vector tiles; supports the scene's feature selection/highlighting controls. |
| Vector data + **SLD** | GeoServer-rendered WMS images; feature selection controls are unavailable. |
| Raster/GeoTIFF + **SLD** | GeoServer-rendered WMS imagery. Raster layers require SLD. |

The assignment must belong to the selected layer, be active, and reference a **Valid** style. Similar style names may represent different formats or assignments; do not select by name alone if the result is unexpected.

### Render layer ids: select rules within an MBStyle

An MBStyle can contain several drawing rules, each with an `id`. **Render layer ids** selects which of those rules apply in this scene. These are not layer identifiers and not feature identifiers.

- `[]` inherits the rule selection on the pinned layer-style assignment.
- A value such as `["area-fill", "area-outline"]` overrides that selection for this scene. Replace these illustrative names with IDs that actually exist in the selected style.
- Use a JSON array of unique, nonempty strings. Unknown or duplicate IDs are rejected.
- Only MBStyle supports this selection. Leave the field empty (`[]`) for SLD.
- The effective MBStyle selection must contain at least one compatible vector drawing rule. Background, raster, and hillshade rules cannot render a vector scene layer.

### Make a style available to a layer

This is catalog preparation, usually performed by someone responsible for the data and cartography.

1. Open **Geodata Providers → Layers**, then select the layer.
2. Find **LAYER STYLE ASSIGNMENTS** near the bottom.
3. Click **Add another Layer Style Assignment**.
4. Choose the shared **Style**, assign **Default** or **Alternate**, and enable **Is active**.
5. For MBStyle, supply the ordered **Style layer ids** that apply to the layer. For SLD, leave these as `[]`.
6. Save the layer. Return to the scene and refresh its style choices if necessary, saving unfinished scene work before navigating away.

![Layer style assignments in the catalog layer form](images/14-layer-style-assignments.jpg)

*Figure 8. Layer assignments connect shared styles to a particular layer.*

### Create or edit a shared style

Open **Geodata Providers → Style → Add Style**, or choose an existing style. The inspected form has these sections:

| Section | Why and how |
| --- | --- |
| **Identity** | Choose **Geodata engine** and optional **Workspace**. A blank workspace means a global engine style. Enter **Name** as the provider identifier, **Title** for people, and **Description** to explain the intended appearance. |
| **Content** | Select **SLD** or **MBStyle**. Upload `.sld`, `.json`, or `.mbstyle`, or paste the corresponding XML/JSON into **File content**. **File name** records the style filename. This form edits style content; it is not a scene-level color-picker. |
| **Sprite asset** | Optionally associate a sprite sheet used by an MBStyle for icons/patterns. Leave blank if the style does not need one. |
| **Validation Result** | Check **Validation state** and **Validation errors** after saving. Scenes require a Valid style. |
| **Remote Result** | Inspect provider synchronization status and any remote error. A locally valid file does not by itself prove successful remote rendering. |
| **Sync Result** | Inspect the last synchronization state, timestamp, and error when diagnosing provider differences. |
| **Metadata** | Expand for the additional record metadata shown by the installation. It is not where scene opacity or stack order is configured. |

![Shared style content and validation fields](images/13-shared-style.jpg)

*Figure 9. Shared styles use uploaded or pasted SLD/MBStyle content.*

To change colors, line widths, symbols, or data classification, update the style's XML/JSON using the applicable format. Prefer a new alternate style when you want a different appearance for one narrative, then assign it to the layer and choose it in that scene. Review existing uses before changing a shared style in place.

## 7. Show or highlight selected features

These controls appear for vector data with an MBStyle. They are hidden for SLD/WMS and raster rendering.

![MBStyle feature selection controls](images/15-feature-selection.jpg)

*Figure 10. The saved scene uses Only selected features, the STATGEB identifier, and three selected values. The selected areas render over the basemap.*

| Feature mode | Effect | Use it for |
| --- | --- | --- |
| **All features** | Draw the whole layer | An overview or context scene. Keep Feature ids empty (`[]`). |
| **Only selected features** | Restrict the layer to the selected features | A close look at a few neighborhoods or routes. |
| **Highlight selected features** | Emphasize selected features within the layer | A comparison that retains surrounding context. Review the effect in the preview and the web app. |

1. Choose an MBStyle assignment on the scene layer.
2. Select **Only selected features** or **Highlight selected features**.
3. Choose **Feature ID attribute**, preferably a stable, unique identifier. For example, the demonstrated statistical-area layer offers `STATGEB`.
4. Click **Pick features on map** and select features in the preview. Review the **Feature ids** values it fills in. Use **Clear selection** to reset the selection.
5. If entering values manually, use a JSON array such as `[101, 102]` or `["district-a", "district-b"]`, matching the attribute's actual value type. These are illustrative values, not guaranteed IDs in your data.
6. Save the scene and check the web app.

Selection modes require an identifying attribute and at least one unique feature value. Use strings or numbers, not objects or booleans. Selecting a feature on the map and choosing which MBStyle rules to render are separate operations.

## 8. Place scene changes in the story

Creating a scene saves a map state. A **Map scene** Editor.js block tells the web app when to use it.

1. Save the scene and return to the story.
2. In **Story → Content**, focus the narrative position where the map should change.
3. Click **+ → Map scene**. Filtering for “Map” is convenient.
4. In **Map switches to scene**, choose the saved scene.
5. Add nearby text explaining what readers should notice, then save the story.

![A Map scene anchor selecting scene 1-1](images/10-map-scene-anchor.jpg)

*Figure 11. The anchor chooses a saved scene and offers Open scene for further configuration.*

The first scene in scene order is shown before the first anchor. Subsequent scenes need an anchor to become part of the narrative. The Map scenes collection reports:

| Story placement | Meaning | Action |
| --- | --- | --- |
| **Shown before the first anchor** | This is the initial scene | Check that it is the intended opening view. |
| **Anchored** | At least one Map scene block references it | Check that the block sits at the right place in the text. |
| **Not anchored — never shown** | A later scene exists but is not placed | Add a Map scene block selecting it, or remove the unused scene if it is unnecessary. |

The numbering shown in the scene dropdown is a human-readable list position; do not confuse it with the scene's stored Order value, which may begin at 0.

If the block says the story has no saved scenes, save the story, create and save a scene, then return to select it. To delete an anchored scene, first remove its Map scene block(s) from the story and save the story. The admin protects referenced scenes against deletion.

## 9. Add simulation maps and results

These are optional. A scene can show map outputs and replay from a simulation, while a result block can show a table or chart from structured output.

### Simulation inside a scene

Click **Add another Simulation** in the scene form. A scene supports one simulation group.

![Simulation run, map outputs, stack position, and replay settings](images/06-simulation.jpg)

*Figure 12. Simulation settings. The screenshot shows an unsaved empty group; choose a run to load map outputs.*

| Field | How to use it |
| --- | --- |
| **Run** | Choose an eligible published simulation run. |
| **Map outputs** | After the run loads, select the map outputs to render. They draw together as one group. |
| **Stack order (0 = bottom)** | Place the simulation group above or below catalog layers. Use a position not occupied by a catalog layer. |
| **Show replay** | Enable the run's replay when the run provides suitable replay data. |
| **Loop** | Repeat replay playback. |
| **Replay start s / Replay end s** | Restrict playback using seconds after the run's start. Empty fields use the beginning/end. |
| **Playback rate** | Simulated seconds per real second: 60 means one simulated minute per second. |

Save the scene after configuring the group and verify the replay in the web app. Merely selecting a run does not create a new simulation.

### Structured simulation results in the narrative

1. Save the story, then open **Simulation results → Add simulation result**.
2. Choose **Output** from a published run or comparison. Wait for its available fields to load.
3. Optionally enter a **Caption**; leaving it empty uses the simulation output title.
4. Select a compatible **View type** and its requested fields.
5. Save the result view, return to the narrative, and insert **+ → Simulation result**.
6. Select the saved result view in the block and save the story.

| View type | Use it for | Configuration approach |
| --- | --- | --- |
| **Table** | Inspect detailed values | Choose the fields/columns offered for the output. |
| **Metric grid** | Present key figures | Use a compatible metric-set output and the metrics offered by the form. This choice is disabled for the demonstrated tabular output. |
| **Bar chart** | Compare categories | Choose **Category field** and one or more numeric **Value series**. |
| **Line chart** | Show a meaningful ordered progression | Choose the category/axis and numeric series offered by the form; make sure the ordering makes sense for a line. |

![Simulation result output, view type, category, and value series](images/12-result-view.jpg)

*Figure 13. A bar chart result view exposes fields from the chosen structured output.*

Changing View type changes how the selected output is presented; it does not select another file. A saved result view that is not referenced by a Simulation result block is not shown in the story.

## 10. A complete example

This example uses the Hamburg layers visible in the inspected admin. It illustrates the process; it does not claim a particular access or health finding.

### A. Prepare the draft

Create “Access to pharmacies across Hamburg,” choose the campaign and author, add a short summary and transparency statement, and save as **Draft** with **Save and continue editing**.

### B. Create the opening overview

Add a scene titled **Overview**, Order **0**. Add `Hamburg/bezirke` with the polygon style at stack **0**, then `Hamburg/apotheken` with the point style at stack **10**. Keep opacity **1** initially. Fit to layers, adjust framing, capture the view, and save.

### C. Create a focused view

Add **Harbour detail**, Order **10**. Add the layers needed for this view again: each scene has its own layer collection. Pan/zoom to the area you want to discuss, capture the camera, choose **Ease** or **Fly**, set a brief duration, and save. For feature filtering, use a dataset with an MBStyle assignment and follow section 7; SLD point/polygon styles do not offer feature selection.

### D. Connect the text and maps

Write an opening paragraph explaining the layer and question. The Overview scene supplies the initial map. Add a heading introducing the focused area, insert a **Map scene** block selecting Harbour detail, then explain the pattern visible there and the limits of interpretation. Add an image or source link where it helps. Save the story.

### E. Review the result

Check that both scenes have the intended layers, that points remain above polygons, and that the focused scene is marked **Anchored**. Open the story in the web app and scroll forward and backward across the anchor. Check the cover image, captions, links, and map legibility at a smaller screen size before publication.

## 11. Review, publish, and maintain

### Before publishing

- Title and summary accurately describe the story; the narrative explains sources, dates, units, and limitations.
- Campaign and author are correct; the transparency statement contains the intended public information.
- Hero image and narrative images are appropriate; alternative text/captions communicate their purpose.
- The first scene gives useful context, and every intended later scene is anchored.
- Every scene has the required layer collection, readable styles, sensible opacity, and the correct stack order.
- Precise views were captured and saved; automatic-fit scenes are intentional.
- Feature selections use the right attribute and values.
- Optional results are placed with blocks; chart labels, units, and selected fields make sense.
- The story has been checked in the web app, including backward scrolling and a smaller viewport. An admin preview alone does not verify web app behavior.

Change **Status → Published** and save when ready. The story becomes public only under the conditions in [Publishing](../user-guide/publishing.md), for example a public campaign. Check the story in the web app with the intended audience's access. Publishing the story is not a substitute for preparing its campaign, catalog layers, media, or simulation outputs.

### Maintain an existing story

Save text changes before opening related forms. After changing a shared style, inspect other scenes that use it. When changing data or camera framing, review the narrative so it still describes what readers see. Remove scene anchors before deleting their scenes. Use **Archived** when the story should leave current publication, then verify frontend behavior.

## 12. Troubleshooting

| Symptom | Likely cause | What to check |
| --- | --- | --- |
| Add scene/result action is unavailable | The story has not been saved | Save the draft first, then return to the collection. |
| A later scene never appears | It has no Map scene block, or the block selects another scene | Review Story placement and the narrative anchors. |
| Moving a scene did not change when it appears | Scene Order was changed rather than the narrative | Move the corresponding Editor.js block. |
| Points disappear behind an area | Stack order or opaque fill | Put points above polygons; review opacity and style rules. |
| Map movement was lost | The preview was moved without capture/save | Frame it again, Capture view, and save the scene. |
| Scene layer cannot be saved | Layer is not public/published, or style is missing/invalid | Check catalog visibility and publication, active assignment, and Valid style state. |
| Desired style is absent | It is not assigned to this layer | Add an active Layer Style Assignment on the catalog layer. |
| Feature controls disappear | SLD/WMS or raster rendering is selected | Choose a vector layer with a valid MBStyle assignment. |
| Feature selection is rejected | Missing attribute/values, duplicates, or unsupported values | Select a valid identifying attribute and unique string/number values; clear IDs for All features. |
| Render layer IDs are rejected | Wrong IDs, wrong format, or incompatible rules | Use exact MBStyle rule IDs; use `[]` for SLD. |
| Simulation stack order is rejected | It overlaps a catalog layer position | Give the simulation group a distinct position. |
| Result fields are empty | Output is not selected, still loading, or incompatible | Select an eligible published output, wait for fields, and choose a supported view type. |
| Scene deletion is blocked | The story still references it | Remove the Map scene block(s), save the story, then delete the scene. |
| Text changes disappear after opening a scene | The story form was left unsaved | Save the story before navigating to related forms. |

## Related

- [GeoStories](../user-guide/geostories.md)
- [Publishing](../user-guide/publishing.md)
- [Permissions](../user-guide/permissions.md)
- [Rich content editor](../user-guide/content-editor.md)
- [Geodata](../user-guide/geodata.md)
