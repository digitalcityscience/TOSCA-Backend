# API authentication

How a client proves who it is to the [TOSCA backend](../../GLOSSARY.md) API, and what the backend checks, as the code works today.

## Credentials

DRF tries three credentials in this order and uses the first that applies.

| Order | Credential | Header or cookie | Used for |
|---|---|---|---|
| 1 | Keycloak access token (JWT) | `Authorization: Bearer <access token>` | The web app and partner clients. The normal way to call the API. |
| 2 | DRF token | `Authorization: Token <key>` | Internal calls. No endpoint issues these tokens; an operator creates them. |
| 3 | Session | Session cookie, and `X-CSRFToken` on unsafe methods | The Django admin and browser pages after a Keycloak sign-in. |

The default permission is `IsAuthenticated`. Public endpoints opt out per view, so most reads work without a credential. A request with no credential is anonymous. A request with an invalid Bearer token is refused with `401` even on a public endpoint. The public endpoints are listed in [API getting started](getting-started.md#authentication).

A DRF token carries no Keycloak claims. Requests that use it, or a session, take roles and organization from the stored snapshot of the user's last browser sign-in.

> Note: starting simulation runs (`POST /api/v1/geosimulations/{model_id}/runs/` and `.../comparisons/`) accepts only the Bearer token and the DRF token, never a session cookie. `/api/v1/ogcapi/...` accepts only the Bearer token. The runner callback uses a per-job token instead; see [geosimulations.md](geosimulations.md#runner-callback).

## Get a token

The backend does not issue access tokens and has no login endpoint for API clients. The token comes from the Keycloak realm of the installation, through OpenID Connect. The rest of this section is standard Keycloak behavior, written with placeholders.

1. Read the realm's discovery document at `https://<keycloak-host>/realms/<realm>/.well-known/openid-configuration`. It lists `authorization_endpoint`, `token_endpoint` and `jwks_uri`.
2. Ask the operator for a client registered in that realm. Its id or audience must be accepted by the backend; see [What the backend checks](#what-the-backend-checks).
3. Use the flow that fits the client.

| Client | Flow | Outline |
|---|---|---|
| Web app with a signed-in person | Authorization code with PKCE | Send the browser to `authorization_endpoint` with `response_type=code`, `client_id=<client-id>`, `redirect_uri`, a `code_challenge` (method `S256`) and `scope=openid`. Post the returned `code` and the `code_verifier` to `token_endpoint` with `grant_type=authorization_code`. A public client needs no secret. |
| Service or script | Client credentials | Post `grant_type=client_credentials` with the client id and secret to `token_endpoint`. The client must be confidential and have service accounts enabled. |

The token response holds `access_token` and `expires_in`. Send the access token, not the ID token. Request a new one before it expires; use the `refresh_token` of the code flow when the client has one.

## Send the token

```http
GET /api/v1/campaigns/ HTTP/1.1
Host: <your-tosca-api>
Authorization: Bearer <access token>
Accept: application/json
```

Send the header on every call that needs it. The backend keeps no session for Bearer requests, and a Bearer request never changes the stored sign-in snapshot.

## What the backend checks

`KeycloakTokenAuthentication` passes the token to `verify_and_decode_token`, which checks in this order:

| Check | Rule | Setting |
|---|---|---|
| Signature | RS256 only. The key is picked by the token's `kid` from the realm's JWKS. Keys are cached in memory and fetched again for an unknown `kid`. | `KEYCLOAK_JWKS_URL`, `KEYCLOAK_JWKS_CACHE_SECONDS` |
| Issuer | `iss` must equal the configured issuer. | `KEYCLOAK_ISSUER` |
| Audience | `aud` must contain one of the allowed audiences. If `aud` is missing or does not match, the token is still accepted when its authorized party `azp` is one of the same values. | `ALLOWED_TOKEN_AUDIENCES` |
| Required claims | `exp`, `iat`, `iss` and `sub` must be present. | none |
| Time | `exp`, `iat` and `nbf` are checked with a tolerance for clock drift. | `JWT_LEEWAY_SECONDS` |

`KEYCLOAK_JWKS_URL` and `KEYCLOAK_ISSUER` default to values derived from `KEYCLOAK_SERVER_URL` and `KEYCLOAK_REALM`.

After the token passes:

- The user is the one linked to the token's `sub`. On first use the backend creates the user or links an existing one, and then needs the `preferred_username` claim. A local account with its own password is never linked.
- A user marked inactive is refused.
- Roles and organization are read from the token and applied for this request.

> Note: `ALLOWED_TOKEN_CLIENTS` exists in the settings, but no code reads it. It has no effect. The accepted clients are decided by `ALLOWED_TOKEN_AUDIENCES`, through `aud` and `azp`.

## Roles and claims

| Claim | Meaning |
|---|---|
| `realm_access.roles` | The realm roles of the user. The only place roles are read from in a Bearer token. |
| `default_organization` | The organization slug. If it is absent, the first entry of the `organization` list is used, or `organization` as a string. |

Django stores no role assignments; every request derives them from the token.

| Role | Effect |
|---|---|
| `ROLE_<ORG>_READER` | Read access to the role-controlled data of the organization with slug `<org>`. |
| `ROLE_<ORG>_WRITER` | Reader rights, and create and change. |
| `ROLE_<ORG>_ADMIN` | Writer rights, and delete. |
| `DJANGO_STAFF` | Sets `is_staff`. Listed in `KEYCLOAK_DJANGO_STAFF_ROLES`, together with `DJANGO_SUPERADMIN`. |
| `DJANGO_SUPERADMIN` | Sets `is_superuser` and `is_staff` (`KEYCLOAK_DJANGO_SUPERUSER_ROLES`). Not limited to one organization. |
| Value of `GEOSIMULATIONS_OGC_API_ROLE` | Required for the OGC API facade, on top of the model's `run_access`. `DJANGO_SUPERADMIN` does not replace it. |

`<ORG>` is the organization slug in upper case. With several levels for one organization, the highest applies. A name with a project segment grants nothing. A token without `realm_access.roles` leaves the staff flags unchanged. The `ROLE_<ORG>_<LEVEL>` rules, capabilities and scoping are explained in [Authentication and organizations](../architecture/auth-and-organizations.md).

## Errors

| Status | When | Body |
|---|---|---|
| `401` | No credential where one is required. | `{"detail": "Authentication credentials were not provided."}` |
| `401` | The token is malformed, expired, not yet valid, from another issuer or realm, or for another audience. The reason is only logged. | `{"detail": "Invalid or expired token."}` |
| `401` | The user is inactive. | `{"detail": "User inactive or deleted."}` |
| `401` | An unexpected error while checking the token. | `{"detail": "Authentication failed."}` |
| `403` | Signed in, but the role, model permission or feature role does not allow it. | `{"detail": "You do not have permission to perform this action."}` |
| `404` | The object does not exist, or belongs to another organization. | `{"detail": "Not found."}` |

Every `401` carries `WWW-Authenticate: Bearer realm="api"`: refresh the token and retry. A `403` will not change with a new token unless the roles change. Objects of other organizations answer `404`, not `403`.

The OGC facade returns the same statuses as an exception document; see [API getting started](getting-started.md#errors). The simulation run endpoints use their own messages, listed in [geosimulations.md](geosimulations.md#errors).

## Related

- [API getting started](getting-started.md)
- [Authentication and organizations](../architecture/auth-and-organizations.md)
- [Request authorization (interactive diagram)](../visuals/request-authorization.html)
- [Setup and configuration](../guides/setup-and-configuration.md)
- [Glossary](../../GLOSSARY.md)
