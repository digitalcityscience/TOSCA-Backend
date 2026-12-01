# Authentication, authorization and organizations

Keycloak identifies users and assigns their roles. Django verifies the token, turns the roles into capabilities and limits every query to the caller's organization. Django stores no role assignments of its own.

## Building blocks

| Module | Purpose |
|---|---|
| `core/jwt_utils.py` | Verifies a Keycloak access token: RS256 signature (keys from the JWKS URL, cached), issuer, audience, expiry. |
| `authentication/backends.py` | `KeycloakTokenAuthentication` (DRF, Bearer tokens). `KeycloakAdapter` and `NoSignupAccountAdapter` (allauth, browser and admin login). |
| `authentication/identity.py` | Maps a token `sub` to a Django user through an allauth `SocialAccount`. Creates or links the user on first use. |
| `authentication/role_sync.py` | Reads roles and the default organization from token data, parses role names, picks the highest level per organization, sets `is_staff` and `is_superuser`, runs login checks. |
| `authentication/models.py`, `role_registry.py`, `keycloak_admin.py` | `KeycloakRole` catalog of conforming role names, filled at login and by the Keycloak Admin API. |
| `organizations/models.py` | `Organization`, `OrganizationAppEntitlement`, `UserAuthorizationSnapshot`. |
| `organizations/policy.py` | Resolves a user's claims (live claims, else stored snapshot). Defines the level-to-action table. |
| `organizations/auth_backend.py` | `OrgRolePermissionBackend`: answers `has_perm()` from role level, app entitlement and role-controlled models. |
| `organizations/permissions.py` | DRF permission classes, queryset scoping helpers, `OrgScopedAdminMixin` for the Django admin. |
| `core/permissions.py` | `IsActive`: authenticated and active user. |

## How it works

### How a request is authorized

```mermaid
sequenceDiagram
    participant C as Client
    participant K as Keycloak
    participant D as Django
    participant DB as Database
    C->>K: Sign in
    K-->>C: Access token (roles, organization)
    C->>D: API request with Bearer token
    D->>K: Fetch signing keys (cached)
    D->>D: Verify signature, issuer, audience, expiry
    D->>DB: Find or link user by sub
    D->>D: Read roles, set staff flags, attach claims
    D->>DB: has_perm: organization and app entitlement
    D->>DB: Query filtered to the caller's organization
    D-->>C: Response (404 for other organizations' objects)
```

1. The client sends `Authorization: Bearer <token>`. DRF tries `KeycloakTokenAuthentication`, then DRF token authentication, then session authentication.
2. `verify_and_decode_token` checks signature, issuer, audience and expiry. It requires the claims `exp`, `iat`, `iss` and `sub`. A token whose `aud` does not match is accepted when its `azp` is an allowed audience. Failures return a generic 401.
3. `user_for_token_claims` finds the user by the `keycloak` `SocialAccount` whose `uid` is the token `sub`. On first use it creates the user or links an existing one. It refuses to link a user that is linked to another Keycloak identity or that has a local password.
4. `realm_access.roles` and the organization claim (`default_organization`, or the first entry of `organization`) are read. `is_superuser` and `is_staff` follow the roles. If the token has no role claim, the existing flags stay unchanged.
5. The roles are reduced to `{organization slug: level}` and attached to the user for this request. A Bearer request never writes the stored snapshot.
6. The view checks capability. DRF model permission classes call `has_perm()`. The backend allows an action when the user's level in the default organization permits it, the organization is entitled to the app, and the model is role-controlled. Active superusers always pass.
7. The view checks organization scope. `OrgScopedPermission`, `CampaignScopedPermission` and `WorkspaceOwnedScopedPermission` require some role in the caller's organization and, for an object, that it belongs to that organization.
8. Querysets are filtered with `org_scoped_queryset`. An object of another organization is not in the queryset, so the API returns 404, not 403.

Browser and admin requests use a session. On login, `KeycloakAdapter` reads roles from the access token, ID token and userinfo, sets the staff flags and stores the claims in `UserAuthorizationSnapshot`. Later session requests read that snapshot. A login without role claims does not overwrite an earlier snapshot. With no live claims and no snapshot, the user has no organization permissions.

Local signup is disabled. Only Keycloak login creates accounts.

### Roles and capabilities

Organization roles are named `ROLE_<ORG>_<LEVEL>`, for example `ROLE_DCS_WRITER`. `<ORG>` is the organization slug in upper case. The slug has no underscore. A name with a project segment, `ROLE_<ORG>_<PROJECT>_<LEVEL>`, is cataloged but does not grant access. If several levels are present for one organization, the highest applies.

| Role | Django effect |
|---|---|
| `ROLE_<ORG>_READER` | `view` on role-controlled models of the organization. |
| `ROLE_<ORG>_WRITER` | `view`, `add`, `change`. |
| `ROLE_<ORG>_ADMIN` | `view`, `add`, `change`, `delete`. |
| `DJANGO_STAFF` | `is_staff`: may enter the Django admin. Gives no extra data access. |
| `DJANGO_SUPERADMIN` | `is_superuser` and `is_staff`. Not limited to one organization. |

Capabilities apply to the apps and models in `TOSCA_PERMISSION_MODELS`: `campaigns`, `geostories`, `events`, `feedback`, `geodata_providers`, `external_catalog` and `geosimulations`. Custom permissions are never granted by the backend. Models without an owning organization (event types, taxonomies, geodata engines) can be changed or deleted only by superusers.

### Organization scope

- `Organization` has a unique `slug`, a `name`, an optional `keycloak_org_id` and `is_active`. A login with an unknown organization slug creates the row.
- Objects point to an organization through a foreign key, for example `Campaign.organization` and `MediaAsset.owner_org`. Some reach it through a parent: events and stories through their campaign, stores and layers through their workspace.
- `OrganizationAppEntitlement` lists the apps an organization may use. `has_perm()` denies an app that is not listed.
- DRF views filter with `org_scoped_queryset` and set the organization of new objects with `resolve_write_organization`. Serializers call `validate_campaign_organization` and `validate_workspace_organization` to reject references to another organization.
- Admin classes use `OrgScopedAdminMixin`. It filters `get_queryset` by `org_lookup` (default `organization__slug`) and requires `is_staff`. Capability comes from `has_perm()`.
- Superusers and `DJANGO_SUPERADMIN` holders see all organizations. A user with no organization sees no rows.
- At login, a user with no organization, or with an organization but no role for it, gets a warning. Login is not blocked.

### Management commands

- `sync_keycloak_roles [--dry-run] [--no-deactivate]` copies realm role names into the `KeycloakRole` catalog through the Keycloak Admin API. Roles that disappear are deactivated, not deleted.
- `link_keycloak_identity <username> <sub>` links a Keycloak identity to an existing local user.

## Configuration

| Setting / environment variable | Use |
|---|---|
| `KEYCLOAK_SERVER_URL`, `KEYCLOAK_REALM` | Keycloak server and realm. |
| `KEYCLOAK_CLIENT_ID`, `KEYCLOAK_CLIENT_SECRET` | OIDC client for browser login and the Admin API. |
| `KEYCLOAK_JWKS_URL`, `KEYCLOAK_ISSUER` | Signing keys and expected issuer. Derived from server and realm by default. |
| `ALLOWED_TOKEN_AUDIENCES` | Accepted token audiences (or `azp` values). |
| `JWT_LEEWAY_SECONDS` | Allowed clock difference for `exp`, `iat`, `nbf`. Default 30. |
| `KEYCLOAK_JWKS_CACHE_SECONDS` | Signing key cache time. Default 3600. |
| `KEYCLOAK_DJANGO_STAFF_ROLES`, `KEYCLOAK_DJANGO_SUPERUSER_ROLES` | Roles that set `is_staff` and `is_superuser`. |
| `TOSCA_PERMISSION_MODELS` | Role-controlled models per app (in `settings/base.py`). Its keys are the entitleable apps. |

## Related

- [Permissions (user guide)](../guides/user-guide/permissions.md)
- [Architecture overview](overview.md)
- [Media storage](media-storage.md)
- [Interactive diagram: how a request is authorized](../visuals/request-authorization.html)
- [API authentication](../api/authentication.md)
- [Glossary](../../GLOSSARY.md)
