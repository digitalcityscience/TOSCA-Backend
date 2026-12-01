# Event taxonomy

Event types and taxonomy dimensions classify events consistently, so that filtering, search and the web app can use them. This page shows how to pick them while editing an event and what the type fields mean.

## Steps

### Select taxonomy terms while editing an event

1. Choose the **Event type** first.
2. Wait for the taxonomy dimension fields that apply to that type to appear.
3. Select the best matching term in each dimension.
4. Do not select the same dimension twice.
5. Save, then reopen the event to check the selections.

The form offers only active, compatible dimensions. An inactive dimension that is already assigned to existing content can stay visible, so you can understand and migrate old data.

### Event type fields

| Field | Meaning |
|---|---|
| **Code** | Stable, unique identifier. Do not change it after the type is in use. |
| **Label** | Name shown to editors and users. |
| **Profile mode** | **Core** uses only the core behavior. **Extension** turns on a named extension profile. |
| **Profile key** | Required for **Extension** and not allowed for **Core**. Names the extension profile. |
| **Is active** | Whether the type is offered for new selections. Turn it off instead of deleting a type that is in use. |

## Rules

- Event types, taxonomy dimensions and taxonomy terms are shared by all organizations. Writers can add them, but only a superuser can change or delete them. See [Permissions](permissions.md).
- Choose the narrowest accurate term, not the most visible one.
- Apply the same criteria to similar events.
- Do not create spelling variants or duplicates to work around a missing term. Ask the responsible administrator to add the term.
- After a shared taxonomy changes, test the filters in the web app.

## Troubleshooting

| Problem | Check |
|---|---|
| A taxonomy field does not appear. | Choose the **Event type** first. Only dimensions that fit the type are shown. |
| You cannot change an event type or term. | Only a superuser can change shared data. Ask an administrator. |

## Related

- [Events](events.md)
- [Permissions](permissions.md)
