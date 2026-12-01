# Safe changes

Many relationships delete their dependents. This page shows how to change or remove objects without losing content.

## Steps

### Change or delete an object safely

1. Record the object and its current public behavior.
2. Check the dependency and usage counts and the related objects.
3. Prefer a change that you can undo.
4. If you must delete, export or record the content you may need later, as your project policy requires.
5. On the final confirmation page, check the name and scope of the target.
6. After the change, test at least one public and one signed-in workflow that the object affects.

## Rules

### Alternatives to deleting

| Object | Safer alternative |
|---|---|
| Campaign | Set **Visibility** to **Private**, or **Status** to **Archived**. |
| GeoStory | Set **Status** to **Draft** or **Archived**. |
| Event | Set **Status** to **Draft** or **Cancelled**. |
| Event type or taxonomy term | Turn off **Is active**, so existing records stay understandable. |
| Layer style assignment | Turn off **Is active**, or change **Role** from **Default** to **Alternate**. |
| Layer | Turn off **Is public**, or unpublish the layer. |
| Footer | Publish a replacement footer. |

### What a deletion affects

- Deleting a campaign permanently deletes its events, event series, GeoStories and feedback. There is no recycle bin.
- Deleting a layer removes its relationships from GeoStories, events and feedback. Check the usage summary first.
- Deleting a store (shown as **Data Store**) or an engine can affect many dependent objects. It may ask for an explicit confirmation.
- Deleting a style may also delete it in GeoServer. A failure there can block the local deletion.
- Removing a layer from a GeoStory scene or an event removes only that relationship, not the layer.
- A scene that a **Map scene** block still uses cannot be deleted. Remove the block first.
- You cannot delete the published footer. Publish another footer first.
- Only the administrator level can delete. See [Permissions](permissions.md).

## Troubleshooting

| Problem | Check |
|---|---|
| A deletion is blocked. | Read the list of protected objects on the confirmation page. Remove or change those first. |
| The **Delete** button is missing. | You need the administrator level, and the object must not be protected, for example the published footer. |

## Related

- [Publishing](publishing.md)
- [Campaigns](campaigns.md)
- [Troubleshooting](troubleshooting.md)
