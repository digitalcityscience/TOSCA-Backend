# Events

Use an event for one occurrence and an event series for occurrences that share content or follow a recurrence rule. This page shows how to create both and how they become public.

## Steps

### Create an event

Open **Events → Events → Add Event**.

| Field | Meaning and guidance |
|---|---|
| **Campaign** | Owning campaign. Its visibility decides whether the event can be public. |
| **Event type** | Optional category used for filtering/classification. |
| **Title** | Public event name. |
| **Summary** | Short listing text, up to 100 characters. |
| **Content override** | Occurrence-specific rich content. Leave null to inherit Series default content. An explicitly empty document suppresses inherited content. |
| **Start datetime** | Start date and time. |
| **End datetime** | End date and time; cannot be earlier than Start datetime. |
| **Location mode** | Physical, Online, Hybrid, By Arrangement, or Home Visit. See the rules below. |
| **Location** | WGS84 map point. Required for Physical and Hybrid; forbidden for Online, By Arrangement, and Home Visit. |
| **Venue address** | Human-readable physical venue. |
| **District** | Area used for display/filtering. |
| **Online url** | Join or information URL. Online and Hybrid need this or Online platform. |
| **Online platform** | Name of the online service; can satisfy online-access validation when no URL is available. |
| **Access notes** | Accessibility, arrival, eligibility, or booking instructions. |
| **Provider name/address/phone/email/social/URL** | Public contact details for the organization providing the event. Publish only information intended for the public. |
| **Language** | One or more supported language codes. |
| **Language note** | Free text allowed only when `other` is included in Language. |
| **Lead name** | Named event lead/contact. |
| **External url** | Canonical external detail or registration page. |
| **Series** | Optional parent Event Series. |
| **Occurrence index** | Position generated within a series; normally system-managed. |
| **Is exception** | Marks an occurrence changed from the recurrence template. |
| **Original start datetime** | Original scheduled time for a moved exception. |
| **Organizer** | Responsible user. |
| **Status** | Draft, Published, or Cancelled. |
| **Visibility** | **Public** or **Private**. A private campaign overrides it. See the rules below. |

#### Location mode rules

- **Physical:** requires a map point.
- **Online:** requires an Online url or Online platform and must not have a map point.
- **Hybrid:** requires both a map point and online access information.
- **By Arrangement / Home Visit:** must not expose a map point; put safe instructions in Access notes.

### Add map layers

In the **Event Layers** section, choose a synchronized layer that is **Published** and **Is public**, and set **Display order**. A layer can appear only once per event. Unlike a GeoStory scene, an event does not pin a style assignment: it uses the layer's default style. See [Geodata](geodata.md).

### Create an event series

Open **Events → Event Series → Add Event Series**.

| Field | Meaning and guidance |
|---|---|
| **Campaign** | Campaign that owns the series and occurrences. |
| **Event type** | Optional shared event category. |
| **Name** | Internal/public identifying name; use a recognizable label. |
| **Created by** | Responsible creator. Read-only; set automatically. |
| **Default content** | Rich content inherited by occurrences without an override. |
| **Series mode** | **Manual Batch** groups manually managed occurrences; **Recurring** generates by rule. |
| **Recurrence type** | Daily, Weekly, or Monthly. Required only for Recurring. |
| **Start date** | First occurrence date; required. |
| **End date** | Last recurrence boundary. For Recurring, use this or Occurrence count, never both. Not allowed for Manual Batch. |
| **Occurrence count** | Number of generated occurrences. Alternative to End date; at least 1. Not allowed for Manual Batch. |
| **Interval** | Repeat every N days/weeks/months; minimum 1. |
| **Start time** | Occurrence start time; required. |
| **End time** | Occurrence end time; required and later than Start time for same-day/recurring generation. |
| **Timezone** | IANA timezone for generation, for example `Europe/Berlin`; required. |
| **By weekday** | Weekday list for weekly recurrence; at least one is required for Weekly. |
| **Monthly rule type** | Day of Month or Nth Weekday; required for Monthly. |
| **Day of month** | Day 1–31 when using Day of Month. |
| **Week of month** | Week 1–5 when using Nth Weekday. |
| **Weekday of month** | Weekday used with Week of month. |
| **Notes** | Internal/editorial notes about the series. |

Manual Batch must not contain recurrence type, end date, occurrence count, weekday, or monthly-rule values. For Recurring, choose exactly one stopping condition: End date or Occurrence count.

## Rules

- An event is public when its **Status** is **Published**, its **Visibility** is **Public** and its campaign is **Public**. A private campaign hides every event in it. See [Publishing](publishing.md).
- **Visibility** on an event defaults to **Public**, also for events created through the API. Set it to **Private** in the admin to hide one event in a public campaign.
- Use **Cancelled** rather than deleting an occurrence that people may already know about.
- Check the following before you publish:
  - The end is after the start.
  - The time zone and daylight saving behavior of recurring dates are right.
  - The location mode rules are met, and no private home location is shown.
  - Public URLs and public contact details work and are meant to be public.
  - Referenced map layers load.

## Troubleshooting

| Problem | Check |
|---|---|
| **The event is published but not public.** | The campaign must be **Public** and the event **Visibility** must be **Public**. |
| **The event cannot be saved.** | Check the end time and the location mode rules above. |
| A layer is missing from the **Event Layers** choices. | The layer must be synchronized, **Published** and **Is public**. See [Geodata](geodata.md). |
| **A recurring series is rejected.** | See [Troubleshooting](troubleshooting.md#event-or-recurrence-validation-fails). |

## Related

- [Campaigns](campaigns.md)
- [Geodata](geodata.md)
- [Event taxonomy](event-taxonomy.md)
- [Publishing](publishing.md)
- [Troubleshooting](troubleshooting.md)
