# Permissions

This page explains which roles let you enter the Django admin, which actions each role allows, and why an organization limits what you see.

Keycloak signs you in and holds your roles. Django does not store role assignments. At sign-in, Django reads your roles and sets your staff and superuser flags. A role change in Keycloak takes effect the next time you sign in.

## Steps

### Find out why a section or object is missing

1. Sign out and sign in again so Django reads your current roles.
2. Check that you use the correct account and organization.
3. Ask an administrator to check your Keycloak roles: `DJANGO_STAFF` (or `DJANGO_SUPERADMIN`) and one `ROLE_<ORG>_<LEVEL>` role for your organization.
4. For geodata, check that the engine is active and available to your organization.
5. When you report the problem, note the page, the action, the object and the time. Do not send passwords or access tokens.

## Rules

### Roles

| Role | What it gives you |
|---|---|
| `DJANGO_STAFF` | Entry to the Django admin. It gives no data access on its own. |
| `ROLE_<ORG>_READER` | View the content of your organization. |
| `ROLE_<ORG>_WRITER` | View, add and change content of your organization. |
| `ROLE_<ORG>_ADMIN` | View, add, change and delete content of your organization. |
| `DJANGO_SUPERADMIN` | Everything, in every organization. It also implies staff access. |

- `<ORG>` is your organization's slug in upper case, for example `ROLE_DCS_WRITER`.
- If you hold several levels for one organization, the highest level applies.
- Only your default organization counts for permissions.
- A GeoServer `ADMIN` role alone does not give you Django staff access.
- Roles grant only these four capabilities. There are no separate publish or synchronize permissions.

You need both: staff access to enter the admin, and an organization role to see and change anything.

### Organization scope

- Campaigns and workspaces belong to an organization. Stories, events and layers belong to an organization through their campaign or workspace.
- You see and change only the content of your organization. Superusers see all organizations.
- An organization can use only the apps it is entitled to. An app that is not enabled for your organization does not appear.
- An engine can be open to all organizations or limited to selected ones.
- Workspace ownership drives the access roles in GeoServer.

### Shared data and exceptions

- Event types, taxonomy dimensions and taxonomy terms belong to no organization. You can add them with a writer role, but only a superuser can change or delete them.
- Engines are shared. You can add one with a writer role, but only a superuser can change or delete it.
- The footer is not controlled by organization roles. Only a superuser, or an account that was given the footer permissions directly, can change it.

### Security rules for editors

- Never share accounts or credentials.
- Do not put private personal information in public fields.
- Do not copy production credentials into screenshots or support tickets.
- Use the least privileged role that permits the task.
- Treat a permission error as an access limit, not as an obstacle to work around.

## Troubleshooting

| Problem | Check |
|---|---|
| You cannot open the Django admin. | You need `DJANGO_STAFF` or `DJANGO_SUPERADMIN`. Sign in again after the role change. |
| You can open the admin but see no content. | You need a `ROLE_<ORG>_<LEVEL>` role for your organization, and your default organization must be set. |
| The **Add** or **Save** button is missing. | Your level is reader. Ask for the writer role. |
| You cannot delete an object. | Deleting needs the administrator level. |
| You cannot change an engine, event type or taxonomy term. | Only a superuser can change shared data. Ask an administrator. |

## Related

- [Campaigns](campaigns.md)
- [Geodata](geodata.md)
- [Troubleshooting](troubleshooting.md)
