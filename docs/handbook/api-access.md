---
id: api-access
title: "Getting in: tokens and checks"
summary: How a program authenticates to /api/v1 and /mcp - the environment token and the access tokens you make in the application, what an unconfigured (open) installation allows, the allowed-hosts check and the other checks every request meets.
order: 2010
since: 0.1.0
tags: [token, bearer, authorization, access token, api access token, mcp access token, open mode, allowed hosts, unauthorized, forbidden, operator, cross-site]
---

# Getting in: tokens and checks

The integration interface (`/api/v1`) and the MCP server (`/mcp`) do not let anyone in without a token. This page explains the tokens, what happens when none is configured and the checks that every request meets before the route is reached. Security as a whole (secrets, the sandbox, hardening) has its own chapter; here is only what you need to make a call.

## Send the token

Send the token in the header `Authorization`:

```
Authorization: Bearer YOUR_TOKEN
```

A request without the header, or with a wrong token, is answered with status 401 and the body `{"detail": "Sign in or send the API token as 'Authorization: Bearer <token>'"}` (also with the header `WWW-Authenticate: Bearer`). The same token opens the browser interface by bearer header; a browser signs in on the page `/login` instead and works with a session cookie, which `/api/v1` does not accept: **`/api/v1` and `/mcp` take the bearer header only.**

## The environment token

The application is started with `OPENARTIFACT_API_TOKEN`, a text of **at least 32 characters** (for example `openssl rand -hex 32`). It is the key of the whole installation: with it a program may do everything the browser may, also what only the operator may (below). Keep it out of scripts you share; for a program use an access token.

## Access tokens

An **access token** is made in the application for one program, so that you can cut that program off without touching anything else.

1. Open the page **Credentials** (under Settings) and press **New access token**.
2. Choose the type, give a **Name** (up to 64 characters) and optionally a description and an expiry.
3. **Copy the token now.** It is shown once, "and cannot be shown again; if it is lost, rotate the credential." Only a hash is kept.
4. Send it as `Authorization: Bearer oa_...` as above.

| Type | Opens |
|------|-------|
| **API access token** | The browser interface (by bearer header), the integration interface and the MCP server, like the environment token, except the calls that only the operator may make. |
| **MCP access token** | The MCP server only. On `/api/v1` it is answered with 401. Use it for an AI client. |

- **Rotate token** makes a new token; the old one keeps working for a grace period (one hour by default), then stops.
- **Revoke** ends every token of the credential at the next request, for good.
- A token that has run out or was revoked is answered with 401 like a wrong one.
- The name of the token is the **author** of what the program writes: a comment made with the token named `ci` has the author `ci`. Only the environment token may give another `author` in the body; with an access token the field is ignored.
- Making an access token needs `OPENARTIFACT_API_TOKEN` to be set: without it the application says "Set OPENARTIFACT_API_TOKEN first: without it nothing asks for a token" (status 409).

### What only the operator may do

The **operator** is the environment token or a signed-in browser. An access token is the key of a program, not of the person who runs the installation, so it may **not** manage credentials, secrets, providers and the instance settings that decide where credentials go. Such a call is answered with 403 and the body `{"detail": "Only the operator (the environment token or a signed-in browser) may do this; a managed token may not"}`. Cards, comments, lanes, runs and executions are open to access tokens.

## Open mode: no token configured

When `OPENARTIFACT_API_TOKEN` is empty, the installation is in **open mode**:

- The pages and the browser interface are open to everyone who reaches the address; there is no sign-in.
- The integration interface and the MCP server **refuse every call** with status 401 and the text "The API token is not configured (set OPENARTIFACT_API_TOKEN)". They are made to be reached from outside, so they never run without a token.
- An installation that listens on a network address (not only on this machine) **refuses to start** without a token, unless `OPENARTIFACT_ALLOW_OPEN_NETWORK=true` is set. On the same machine only (`localhost`) it starts open.

For a script, set a token. Open mode is for trying the application alone on your own machine.

## The allowed hosts

`OPENARTIFACT_ALLOWED_HOSTS` is a comma separated list of the host names the application answers to (`example.com, *.example.org`; a pattern with `*.` matches the names below it). A request whose `Host` header is not on the list is refused with status 400, the plain text `Invalid host header`, and no body of JSON. The check protects against pages of other sites that point their own name at your machine.

- With the list **empty and a token set**, every host is accepted (the token protects).
- With the list empty and **no token**, only `localhost`, `127.0.0.1` and `[::1]` are accepted.
- `/health` is open under any host name, so that health checks of a container work.
- A call by IP address needs that address on the list too, once the list is set.

## The other checks

Every request, also with a good token, meets these checks first:

| Status and text | When |
|-----------------|------|
| 400 `Invalid host header` | The host check above. |
| 413 `The request is too large` (plain text) | The body is larger than `OPENARTIFACT_MAX_REQUEST_BYTES` (1 MiB by default). |
| 403 `Cross-site request refused` or `Cross-origin request refused` | A **browser** request from another site (header `Sec-Fetch-Site: cross-site` or `same-site`, or an `Origin` that differs from the host) with a method that changes something. A script sends neither header and is not affected. |
| 415 `Send the body as application/json` | A call that changes something under `/api/` with a body that is not `application/json` (or a type ending in `+json`). Add `-H "Content-Type: application/json"` to curl. |

There is **no rate limit** on the interface of its own. The limits that exist are those of the data (lengths and counts, named per route) and the queue of runs ([Pipelines, runs and executions](api-runs.md)).

## Typical mistakes

| What you see | Cause and cure |
|--------------|----------------|
| 401 on every call although the token is right | The token has fewer or other characters than the configured one (copy errors, a trailing newline), or an access token of the MCP type is used on `/api/v1`. |
| 401 "The API token is not configured (set OPENARTIFACT_API_TOKEN)" | Open mode. Set the token and restart. |
| 403 "Only the operator ..." | The call is for the operator. Use the environment token, or do it in the browser. |
| 400 `Invalid host header` | Add the host name you call to `OPENARTIFACT_ALLOWED_HOSTS`, or call by a listed name. |
| 415 "Send the body as application/json" | Add the header `Content-Type: application/json`. |

## Related pages

[Errors and status codes](api-errors.md); [The MCP server](api-mcp.md); [Cards, lanes and comments](api-cards.md).
