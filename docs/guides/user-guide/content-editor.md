# Rich content editor

The rich content editor (Editor.js) is where you write the text of GeoStories, events, event series defaults, footer documents and layer descriptions. The system checks and cleans the document before it saves.

## Steps

### Write rich content

1. Use the visible editor controls. Do not edit stored JSON.
2. Break long text into short sections with meaningful headings.
3. Use descriptive link text. Avoid "click here".
4. Give every image a caption. The caption is also its alternative text. Saving fails for an image without one.
5. Save as **Draft**, then reopen the object to check that the content was stored correctly.
6. Check the result at narrow and wide screen sizes when you can.

### Check accessibility

- Use headings in order. Do not pick a level only for its size.
- Make linked text describe its destination.
- Do not give instructions that depend only on color or position.
- Use lists for real sequences or collections.
- Write dates, times, places and access instructions without ambiguity.

## Rules

### Content profiles

- Full content areas accept paragraphs, headings (levels 1 to 4), ordered and unordered lists, quotes, delimiters, code and images. GeoStories also accept **Map scene** and **Simulation result** blocks. Footer documents offer heading levels 1 to 3.
- Layer descriptions use a smaller profile: paragraphs, headings and lists only, with heading levels 2 to 4. A level 1 heading is reserved for the page title.
- Inline formatting is limited to bold, italic, code and links. Links must use `http`, `https` or `mailto`.
- The **Checklist** list style that the editor menu shows is not accepted when you save. Use an unordered list.
- Unsupported blocks, invalid structure and unsafe markup are rejected or removed. If an older or pasted block fails, recreate it with a supported editor control. Do not force raw JSON.

### Inheritance in events

- An event with no **Content override** inherits the **Default content** of its event series.
- An explicitly empty event document hides the inherited series content.
- Editing the override of one event does not change the series default or other events.

## Troubleshooting

| Problem | Check |
|---|---|
| Rich content fails to save. | Remove or recreate unsupported blocks with the visible editor controls. |
| A layer description is rejected. | Use only paragraphs, headings 2 to 4 and lists. |
| An image block is rejected. | Add a caption. |
| A list is rejected. | Do not use the **Checklist** style. |
| Pasted text fails. | Do not paste raw Editor.js JSON or unsafe markup. |

## Related

- [GeoStories](geostories.md)
- [Events](events.md)
- [Footer](footer.md#add-footer-documents)
- [GeoStory authoring](../geostory-authoring/geostory-authoring.md)
