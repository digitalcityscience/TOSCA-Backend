# Footer

The footer holds the logos and documents (such as privacy and imprint pages) that the web app shows on every page. You edit a draft footer and then publish it. Publishing saves an unchangeable snapshot for the public. Only one footer is published at a time.

## Steps

### Create or edit a footer

1. Open **Footer editor → Footers**.
2. Select **Add Footer**, or open an existing footer.
3. Enter a unique **Name**. This is the name editors see.
4. Add logo rows and document rows.
5. Save and review the draft.
6. Publish the complete footer. See [Publish a footer](#publish-a-footer).

The **Publication** section is read-only. It shows **Is published**, **Publication version**, **Published at** and **Published by**.

### Add logos

| Field | Meaning and guidance |
|---|---|
| **Image** | A PNG, JPG, JPEG or WebP logo file. |
| **Alt text** | Required. The accessible name. Name the organization or the purpose of the logo. |
| **Destination url** | Optional link opened when the logo is selected. Use a complete HTTPS URL. |
| **Display order** | Position in this footer. Lower numbers appear first. Changing one number moves that row there and shifts the others. |
| **Is active** | Only active logos are published. |

Use consistent image sizes and meaningful alternative text. Do not start with "image of" unless that adds information.

### Add footer documents

Footer documents are pages such as Privacy, Accessibility or Imprint.

| Field | Meaning and guidance |
|---|---|
| **Title** | Required. The public link and page title. |
| **Slug** | The path of the page in the web app, without a leading slash, for example `privacy`. Use lowercase letters, numbers and single hyphens. It must be unique within the footer. |
| **Content** | The page text, written in the [rich content editor](content-editor.md). |
| **Display order** | Position in this footer. Lower numbers appear first. Changing one number moves that row there and shifts the others. |
| **Is active** | Only active documents are published. An active document must have content. |

### Publish a footer

1. Check every active logo, its alternative text and its destination URL.
2. Open every active document and check its title, slug, headings, links and content.
3. Check that the display order puts the most important items first.
4. Save the footer.
5. In the footer list, select **Publish** in the **Publish** column. The button reads **Republish** for the footer that is live.
6. Read the confirmation page, then confirm.
7. Check the public footer and the document pages.

## Rules

- Publishing replaces the public footer in one step. Edits after publishing do not change the public footer until you publish again.
- You cannot delete the published footer. Publish another footer first.
- There is no fixed limit on logos or documents. Display order decides what stays visible when space runs out:
  - Logos wrap onto more rows on narrow screens. Put the most important partners first.
  - Documents show as links in one row while they fit. The last ones by display order move into a **More** menu on smaller screens.
- Above 8 active logos or 6 active documents, the admin shows a warning when you save and on the publish confirmation page. The warning never blocks publishing.
- The footer is not controlled by organization roles. See [Permissions](permissions.md).

## Troubleshooting

| Problem | Check |
|---|---|
| Publishing fails with "has no content". | An active document has an empty **Content**. Add content or turn off **Is active**. |
| A document page does not open. | Check the **Slug** and that the document is active and published. |
| The footer menu or **Publish** button is missing. | Footer changes need a superuser account. See [Permissions](permissions.md). |

## Related

- [Publishing](publishing.md)
- [Safe changes](safe-changes.md)
- [Rich content editor](content-editor.md)
