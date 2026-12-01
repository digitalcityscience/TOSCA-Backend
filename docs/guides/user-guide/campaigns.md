# Campaigns

A campaign groups the GeoStories, events, event series and feedback forms of one organization under one visibility setting. Create the campaign before its content.

## Steps

### Create a campaign

1. Open **Campaigns → Campaigns → Add Campaign**.
2. Select the owning **Organization**. If the field is read-only, your organization is used.
3. Enter the **Title** and **Summary**.
4. Start with **Status: Draft** and **Visibility: Private**.
5. Save the campaign.
6. Add and review its GeoStories and events.
7. When the campaign is ready, set **Status** to **Active** and set the intended **Visibility**.

### Fields

| Field | Meaning | How to fill it |
|---|---|---|
| **Organization** | The organization that owns the campaign. | Select the organization responsible for the content. It cannot be deleted while a campaign refers to it. |
| **Title** | Public campaign name. | Use a clear, unique title. HTML is sanitized. |
| **Summary** | Longer introduction. | Explain the topic, area, audience and time period. HTML is sanitized. |
| **Status** | Lifecycle: Draft, Active or Archived. | Use Draft while preparing, Active for current work, and Archived when the initiative is kept but no longer current. |
| **Visibility** | Public or Private. | Private keeps all campaign content private. Public allows public access to content that is also published. |
| **Created by** | The creator, recorded for auditing. | Select the responsible editor. |

The ID and the created and updated timestamps are set by the system.

### Check before you activate or make public

- Confirm the organization. Moving ownership later can change who may edit the campaign.
- Review all GeoStories, events, event series and feedback in the campaign.
- Confirm that draft items are still draft.
- Check public contact information and linked media.
- Check that map layers do not show restricted data.

### Withdraw a campaign

Set **Visibility** to **Private**. This hides all campaign content without deleting it.

## Rules

- A campaign's **Visibility** decides whether its content can be public. A GeoStory or event is public only when it is published and its campaign is **Public**. See [Publishing](publishing.md).
- **Status** does not hide content. **Archived** marks the campaign as no longer current and moves its media files to archive storage. Use **Private** to hide content.
- Deleting a campaign is permanent. It also deletes its events, event series, GeoStories and feedback. The confirmation page shows the counts. Stop if a count is unexpected. Prefer **Private** or **Archived** when you may need the content later. See [Safe changes](safe-changes.md).
- There is no recycle bin for campaigns.

## Troubleshooting

| Problem | Check |
|---|---|
| The **Organization** field is read-only. | You are not a superuser. The campaign belongs to your own organization. |
| You get "Could not determine an organization for this campaign." | Your account has no default organization. Ask an administrator. |
| A published GeoStory is not public. | The campaign is **Private**. See [Publishing](publishing.md). |

## Related

- [Publishing](publishing.md)
- [GeoStories](geostories.md)
- [Events](events.md)
- [Safe changes](safe-changes.md)
- [Permissions](permissions.md)
