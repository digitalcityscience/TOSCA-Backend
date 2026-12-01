# Quick starts

These short recipes cover the common tasks. Follow the linked page when a field or an error needs more explanation.

## Steps

### Publish a GeoStory with a styled layer

1. Create a private draft [campaign](campaigns.md).
2. Add and publish the workspace and layer in GeoServer.
3. [Synchronize GeoServer](geodata.md#2-synchronize-geoserver).
4. Check that the layer is **Published** and **Is public**.
5. Add the sprite if needed, create the style, and add a **Default** layer style assignment on the layer.
6. [Create the GeoStory](geostories.md), add a scene, and add the layer to it. Leave **Style** on the default, or pin the intended assignment.
7. Insert a **Map scene** block in the story where the map should switch, and add alternative text to the hero image.
8. Publish the GeoStory, then make the campaign **Public** when the collection is ready.

### Create a recurring event series

1. Create or select the [campaign](campaigns.md).
2. Check the [event type and taxonomy](event-taxonomy.md).
3. Create an event series with **Series mode** set to **Recurring**.
4. Set the recurrence type, interval, start date and time, time zone, and exactly one stopping condition.
5. For weekly recurrence, select the weekdays. For monthly recurrence, complete the matching monthly rule.
6. Review the generated events, location mode, contact information and inherited content.
7. Publish only the intended events, then check the campaign visibility.

### Replace the public footer

1. Open or create a footer draft.
2. Add active logos and documents with unique display orders.
3. Check alternative text, HTTPS destinations, document slugs and content.
4. Save and review the draft.
5. Publish the replacement footer.
6. Check the live footer and the document pages before you consider deleting the old footer.

### Update a GeoServer layer safely

1. Check where the layer is used and note its GeoStories, events and feedback forms.
2. Make the change in GeoServer.
3. Run the synchronization in Django.
4. Review the publishing state, title, description, URL, styles and errors.
5. Test representative GeoStories and events.
6. If the change breaks them, restore the GeoServer configuration or use a new layer. Do not delete a widely used layer.

## Related

- [Troubleshooting](troubleshooting.md)
- [Publishing](publishing.md)
- [Safe changes](safe-changes.md)
