# Publishing

Publishing is controlled at several levels: an item that is marked published is not public when its campaign or layer is private. This page lists what makes each item public and how to withdraw it.

## Steps

### Release content in the right order

1. Keep the campaign **Private** while you build content.
2. Synchronize and verify the map layers.
3. Validate styles and sprites and set the default style assignments.
4. Review GeoStories and events as **Draft**.
5. Publish the intended GeoStories and events.
6. Make the campaign **Public** when the whole collection is reviewed.
7. Check the public result while signed out, or in an approved public test session.

### Run the publishing checklist

- Keep new content in **Draft** until links, dates, images, map layers and alternative text are checked.
- Give every image meaningful alternative text.
- Check **Display order** values. Lower numbers appear first.
- Save the object, reopen it and check its inline records before you publish.

## Rules

### What makes an item public

| Item | It is public when | Safe way to withdraw it |
|---|---|---|
| Campaign | **Visibility** is **Public**. **Status** does not change this. | Set **Visibility** to **Private**. |
| GeoStory | **Status** is **Published** and its campaign is **Public**. | Set the GeoStory to **Draft** or **Archived**, or make the campaign **Private**. |
| Event | **Status** is **Published**, **Visibility** is **Public**, and its campaign is **Public**. | Set the event to **Draft** or **Cancelled**, or make the campaign **Private**. |
| Event series | The series groups and generates events. Each event is checked on its own. | Stop or edit the generation, then update the affected events. |
| Layer | **Publishing state** is **Published** and **Is public** is on. | Turn off **Is public**, or unpublish the layer. |
| Style | The style is valid, assigned and synchronized. | Deactivate or change the assignment. Do not delete a style that is in use. |
| Footer | The footer is published. The public site serves its saved snapshot. | Publish a replacement footer. |

### Important distinctions

- **Status** describes the lifecycle. **Visibility** controls the audience.
- A private campaign hides everything in it, whatever the status of the items.
- Event **Visibility** defaults to **Public**. Setting it to **Private** hides that one event even in a public campaign.
- A GeoStory's hero image becomes public only when the campaign is **Public** and the GeoStory is **Published**.
- A published layer that is not **Is public** cannot be used in a GeoStory or event.
- Footer edits do not change the live footer until you publish it again.

## Troubleshooting

| Problem | Check |
|---|---|
| Content is saved but not public. | Check the whole chain: campaign **Public**, item **Published**, layers published and public, footer published after the last edit. |
| An event is published in a public campaign but not public. | Its **Visibility** is **Private**. |
| A hero image is not public. | The campaign must be **Public** and the GeoStory **Published**. |

## Related

- [Campaigns](campaigns.md)
- [GeoStories](geostories.md)
- [Events](events.md)
- [Footer](footer.md)
- [Safe changes](safe-changes.md)
- [Interactive explorer: who can see an item](../../visuals/publishing-visibility.html)
