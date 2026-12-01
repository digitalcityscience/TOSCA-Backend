# Troubleshooting

This page lists the common problems in the Django admin and where to look first.

## Content is saved but not public

Check the whole chain, not only the status of the item:

- The campaign is **Public**.
- The GeoStory or event is **Published**, and an event's **Visibility** is **Public**.
- Every referenced layer is **Published** and **Is public**.
- The footer was published after the last edit.
- You are testing the right installation and URL.

See [Publishing](publishing.md).

## An admin section or object is missing

- Sign out and sign in to refresh your roles.
- Check that you use the correct organization and account.
- Ask an administrator to check `DJANGO_STAFF` or `DJANGO_SUPERADMIN`, your `ROLE_<ORG>_<LEVEL>` role, and any organization limit on the engine.

See [Permissions](permissions.md).

## A layer is unavailable in a GeoStory or event

- Synchronize the engine.
- Check that the layer is both **Published** and **Is public**.
- Fix publishing or sync errors.
- Check that the store belongs to the layer's workspace.

## A style cannot be selected or saved

- Fix the validation errors first.
- Check that the style, sprite, workspace and layer use the same engine.
- For an MBStyle, enter the **Style layer ids** when they cannot be worked out automatically.
- Check that the sprite index contains every icon or pattern that the style names.
- Check that a layer has only one active **Default** assignment.

## Sprite validation fails

- Use PNG images.
- Provide a non-empty JSON index with `width`, `height`, `x`, `y` and `pixelRatio`.
- Keep every indexed rectangle inside the image.
- Provide both the 2x image and its index, or neither.
- Use the same sprite names and logical sizes at 1x and 2x.

## Event or recurrence validation fails

- The end must be after the start.
- Apply the location mode rules in [Events](events.md#location-mode-rules).
- A recurring series needs a recurrence type, a time zone and exactly one stopping condition.
- Weekly rules need weekdays. Monthly rules need a complete monthly rule.
- A manual batch must not contain recurrence-only fields.
- **Language note** needs `other` in **Language**.

## Rich content fails to save

- Remove or recreate unsupported blocks with the visible editor controls.
- For layer descriptions, use only paragraphs, headings 2 to 4 and lists.
- Do not paste raw Editor.js JSON or unsafe markup.

See [Rich content editor](content-editor.md).

## Report a problem

Include the installation, the page URL without secrets, the object ID or name, what you wanted to do, the exact error text, the time, and safe steps to repeat it. Remove usernames, email addresses, credentials, tokens, private URLs and confidential content from screenshots.

## Related

- [Permissions](permissions.md)
- [Geodata](geodata.md)
- [Publishing](publishing.md)
- [Events](events.md)
