---
id: security-access
title: Sign-in and access
summary: The ways in to an instance (open, the access token, tokens you make, single sign-on with an OpenID Connect provider), what a session is and how long it lasts, how to sign out and end sessions, the allowed-hosts check, and what a reverse proxy must pass on.
order: 2150
since: 0.1.0
tags: [sign in, access token, api token, sso, oidc, session, cookie, allowed hosts, reverse proxy, managed token, internal credential]
---

# Sign-in and access

OpenArtifact has one level of rights. Whoever gets in can do everything the application does: there are no separate accounts, roles or teams. What differs is **how** a person or a program gets in, and which settings of the instance close the door. The settings below are set by the operator in the environment of the application and need a restart.

## The ways in

| Way | Set up by | Who uses it | What it opens |
|-----|-----------|-------------|---------------|
| **Open** (no token) | `OPENARTIFACT_API_TOKEN` empty | A person on the same machine | The pages and the browser API. The integration API (`/api/v1`) and the MCP server (`/mcp`) refuse everything. |
| **The access token** | `OPENARTIFACT_API_TOKEN`, at least 32 characters | The operator | Everything, as a bearer header or through the sign-in page. |
| **Single sign-on** | `OPENARTIFACT_OIDC_*` (below) | People of an OpenID Connect provider | The pages and the browser API, like the sign-in with the token. |
| **A token you make** | The tab **Internal** of **Settings > Credentials** | A program, an agent client | The browser API, the integration API and the MCP server (**API access token**), or the MCP server only (**MCP access token**). |

### Open mode

Without a token everyone who can reach the address can use the application. To keep that from happening by accident:

- On an address of this machine only (the default `OPENARTIFACT_HOST=127.0.0.1`) it starts, with a warning. On any other address it **refuses to start** unless `OPENARTIFACT_ALLOW_OPEN_NETWORK=true`; the message names the setting and the token.
- It answers only to the host names `localhost`, `127.0.0.1` and `[::1]` (see the check below).
- Credentials cannot be stored, and Execute Command does not run unless `OPENARTIFACT_CODE_NODES_WITHOUT_TOKEN=true` ([Execute Command](node-code.md)).
- The integration API answers `401` with `The API token is not configured (set OPENARTIFACT_API_TOKEN)`.

### With the access token

Set `OPENARTIFACT_API_TOKEN` (for example `openssl rand -hex 32`) and `OPENARTIFACT_SECRET_KEY` (at least 32 characters, not the default; the application refuses to start otherwise, see [How credentials are stored](security-storage.md)). Then every page, the browser API, the interactive API page and the integration API ask for the token. Only `/health`, the sign-in pages and the static files are open.

- A **browser** that asks for a page without being signed in is sent to the sign-in page (`/login?next=...`); after signing in the browser returns to the page, and a link to a card (`/?artifact=12`, with `&tab=history` or `&workbench=<file id>`) returns to that card. Of the address only the path and these parameters travel in `next`; a search or a filter in it does not. Enter the token in the field **API token** and choose **Sign in**. A wrong token shows `That token is not right.` and costs half a second.
- A **program** sends `Authorization: Bearer <token>`. Without a valid token it gets `401` with `Sign in or send the API token as 'Authorization: Bearer <token>'`.

The access token is the operator's own: it stays valid for as long as the setting holds it, it is not listed on the credentials page and it cannot be revoked there. Change the setting to end it.

### Single sign-on

OpenArtifact can sign people in through an OpenID Connect provider (for example Authelia or Keycloak), next to the token. It uses the authorization code flow with PKCE, checks the signature (asymmetric algorithms only), the issuer, the audience, the expiry and a nonce of the sign-in, and reads the provider's own list of addresses from its discovery document.

| Setting | Meaning |
|---------|---------|
| `OPENARTIFACT_OIDC_ISSUER`, `OPENARTIFACT_OIDC_CLIENT_ID`, `OPENARTIFACT_OIDC_CLIENT_SECRET` | The address of the provider and the client it knows this application as. All three or none; with one missing the application does not start (`OPENARTIFACT_OIDC_ISSUER is missing: single sign-on needs the issuer, the client id and the client secret`). |
| `OPENARTIFACT_OIDC_ALLOWED_EMAILS`, `OPENARTIFACT_OIDC_ALLOWED_USERS`, `OPENARTIFACT_OIDC_ALLOWED_GROUPS` | Who may sign in, comma separated. One match in any list is enough. At least one list is required; the application does not start without one, because everyone who gets in may do everything. |
| `OPENARTIFACT_OIDC_USERS_BY_SUBJECT_ONLY` | `true`: the user list is matched with the subject only, not with the user name (a provider may let people change their name). |
| `OPENARTIFACT_OIDC_SCOPES` | What the sign-in asks for. Default `openid profile email groups`. |
| `OPENARTIFACT_OIDC_BUTTON_LABEL` | The text of the button. Default `Sign in with SSO`. |
| `OPENARTIFACT_PUBLIC_URL` | The public address of this application when the address of the request is not the one the provider must send the browser back to. |

Register at the provider the redirect address `<address of the application>/login/sso/callback`. An e-mail address counts only when the provider says it is verified. SSO needs the access token as well (`OIDC single sign-on needs OPENARTIFACT_API_TOKEN: the token is what closes the application, the sign-in opens it again`). An account that is not on a list sees `This account is not allowed to sign in here.` (status 403).

## Sessions

A sign-in (token or SSO) makes a **session** on the server and gives the browser a random value as its cookie. The server keeps only a hash of that value.

| What | Value |
|------|-------|
| Cookie | `oa_session`, or `__Host-oa_session` when the cookie is `Secure`. HttpOnly, SameSite Strict. |
| Longest life | 30 days (`OPENARTIFACT_SESSION_MAX_DAYS`, 1 to 365) |
| Idle limit | 7 days without a request, 10080 minutes (`OPENARTIFACT_SESSION_IDLE_MINUTES`; 0 means no limit) |
| `Secure` | `OPENARTIFACT_COOKIE_SECURE`: `auto` (follows the scheme of the request, the default), `true`, `false`. `true` also adds the header `Strict-Transport-Security`. |

A session ends when:

- the person signs out (the button **Sign out** in the header; the cookie is then dead on the server, so a copy of it stops working too),
- it is older than the longest life or idle longer than the limit,
- the access token or the secret key changes (every session ends),
- for SSO, the person is no longer on one of the lists (checked at each request; a lock at the provider does not end the session, because there is no refresh),
- the operator ends it: `GET /api/sessions` lists the active sessions (who, since when, until when, never the secret), `DELETE /api/sessions/ID` ends one, `DELETE /api/sessions` ends every other one. There is no page for this; call it with the access token.

## Tokens you make

On the tab **Internal** choose **New token**: a **Type** (**API access token** or **MCP access token**), a **Name** of your own (up to 64 characters, unique, used as the name of the author when the token writes a comment), a **Description** and **Expires** (**Never**, **In 1 day**, **In 30 days**, **In 90 days**, **In 1 year**). Choose **Generate token**. The window **Your new token** shows the token once, in the form `oa_<12 characters>_<secret>`; copy it before you choose **I have copied it**. Only its hash is kept. Use it as `Authorization: Bearer <token>`.

The menu of a row offers **Rotate...** (a new token; the old one keeps working for a grace period, 1 hour by default, `OPENARTIFACT_CREDENTIALS_ROTATION_GRACE_SECONDS`; the row shows **Old token still valid**), **Disable** and **Enable**, **Revoke...** (for good, from the next request) and **Delete...**. The status is **Active**, **Disabled**, **Expired** or **Revoked**.

A token you made may use the application but may not hand out access: it cannot create, change or delete credentials, secrets, providers or the settings of the instance, and cannot list or end sessions. The answer is `403`: `Only the operator (the environment token or a signed-in browser) may do this; a managed token may not`. Making a token needs the access token to be set: `Set OPENARTIFACT_API_TOKEN first: without it nothing asks for a token`.

## The allowed-hosts check

`OPENARTIFACT_ALLOWED_HOSTS` is a comma separated list of the host names the application answers to (`oa.example.com, *.example.org`). A request with another `Host` header gets status `400` and the text `Invalid host header`. The port is ignored, a name is compared in lower case, and `*.example.org` matches `a.example.org` but not `example.org` itself. `*` allows every name. `/health` is reachable under any `Host`, so a health check works whatever the list says.

With an empty list every host is accepted while a token is set (and the start warns: `OPENARTIFACT_ALLOWED_HOSTS is empty: every Host header is accepted; name the host names the application is reached by`). Without a token only the three loopback names are accepted. The check keeps a page of another site, whose name is made to point at your machine, from using the application.

## Behind a reverse proxy

Only set what the application cannot guess:

| What | Why |
|------|-----|
| Pass the original `Host` header | The application refuses a write whose `Origin` differs from `Host` (`403 Cross-origin request refused`), and checks `Host` against the list above. |
| Send `X-Forwarded-Proto` and set `FORWARDED_ALLOW_IPS` to the address the proxy connects from | Otherwise the application sees `http` and `auto` does not make the cookie `Secure`. Or set `OPENARTIFACT_COOKIE_SECURE=true`. |
| Set `OPENARTIFACT_PUBLIC_URL` for single sign-on | The provider sends the browser back to this address. |
| Allow bodies of 8 MiB | The application refuses a larger body with `413` (`OPENARTIFACT_MAX_REQUEST_BYTES`). |
| Do not buffer the event stream and do not strip the security headers | Live updates and the page policy depend on them. |

An example of a proxy and the settings of the instance behind it: [Behind a reverse proxy](operation-proxy.md).

## Typical mistakes

| What you see | Why | Cure |
|--------------|-----|------|
| `Invalid host header` | The host name of the address is not in `OPENARTIFACT_ALLOWED_HOSTS`. | Add it, or use an address that is listed. |
| `That token is not right.` | A wrong access token at the sign-in page. | Use the value of `OPENARTIFACT_API_TOKEN`, not an `oa_` token. |
| `Sign in or send the API token as 'Authorization: Bearer <token>'` | No valid token or session. | Sign in, or send the header. |
| `Cross-origin request refused` or `Cross-site request refused` | A write came from another origin, or a proxy changed `Host`. | Pass `Host` unchanged. |
| `Send the body as application/json` (`415`) | A call to `/api/...` with a body of another type. | Set `Content-Type: application/json`. |
| `The sign-in expired or did not start here. Please start again.` | The single sign-on took longer than ten minutes, or began in another browser. | Start again from the sign-in page. |
| Signed out after a restart | The token or the key changed. | Sign in again. |

## Limits

- One level of rights: a person who gets in can do everything, and a token you made can do everything except hand out access.
- A lock at the SSO provider ends a session only when you remove the person from the lists or end the session yourself.

## Related pages

[The credentials page](security-credentials.md), [How credentials are stored](security-storage.md), [Protection while running](security-running.md).
