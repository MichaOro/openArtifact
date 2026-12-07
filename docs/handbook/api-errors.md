---
id: api-errors
title: Errors and status codes
summary: Every status that /api/v1 and /mcp answer with the exact body - 400, 401, 403, 404, 409, 413, 415, 422, 429 and 502, 503 - what causes it and what to do, and how a program should read an error.
order: 2040
since: 0.1.0
tags: [errors, status codes, unauthorized, forbidden, not found, conflict, too large, validation, detail, code, queued]
---

# Errors and status codes

A refused request has a status and a body. This page lists them with the exact text. The status tells a program what to do; the text tells a person what happened.

## How to read an error

- The body is JSON, `{"detail": "text"}`, with two exceptions: `400` (the host check) and `413` (too large) answer **plain text**.
- Some answers add a second key, **`code`**: a short stable word a program can match on, for example `{"detail": "The artifact is already queued", "code": "queued"}`. The text is for people and may be reworded; the `code` is for programs.
- `422` has two shapes (below).
- A success is 200 (read, change), 201 (created, started), 202 (a start that is queued) or 204 (deleted, no body).

## The statuses

| Status | Body | Cause and what to do |
|--------|------|----------------------|
| 400 | `Invalid host header` (plain text) | The `Host` header is not on `OPENARTIFACT_ALLOWED_HOSTS`. Call a listed name ([Getting in](api-access.md)). |
| 401 | `{"detail": "Sign in or send the API token as 'Authorization: Bearer <token>'"}` | No token, a wrong one, an expired or revoked access token, or an MCP access token on `/api/v1`. The header `WWW-Authenticate: Bearer` is set. |
| 401 | `{"detail": "The API token is not configured (set OPENARTIFACT_API_TOKEN)"}` | Open mode: the installation has no token, and `/api/v1` and `/mcp` refuse every call. |
| 403 | `{"detail": "Only the operator (the environment token or a signed-in browser) may do this; a managed token may not"}` | The call is for the operator and the token is an access token. |
| 403 | `{"detail": "Cross-site request refused"}` or `Cross-origin request refused` | A browser request from another site. A script is not affected. |
| 403 | `{"detail": "...", "code": "not_editable"}` or `"not_deletable"` | A comment of someone else, or an answer or a question. |
| 404 | `{"detail": "Artifact not found"}` and similar texts | The card, comment, execution, pipeline, agent or other object does not exist. |
| 404 | `{"detail": "The artifact was never processed"}` | The run or results of a card that never ran. |
| 409 | `{"detail": "The artifact is being processed"}` | A change or delete of a card a run works on. |
| 409 | `{"detail": "The artifact is already being processed"}` | A second start. |
| 409 | `{"detail": "The artifact is already queued", "code": "queued"}` | The card waits in the queue. |
| 409 | `{"detail": "The emergency stop is on: pipeline processing is stopped. Switch it off to start executions.", "code": "stopped"}` | The emergency stop is on; no start from any source. |
| 409 | `{"detail": "A lane can only be deleted when it contains no artifacts."}` | A lane with cards, or the last lane. |
| 413 | `The request is too large` (plain text) | The body is over `OPENARTIFACT_MAX_REQUEST_BYTES` (1 MiB by default). |
| 415 | `{"detail": "Send the body as application/json"}` | A body that is not JSON; set `Content-Type: application/json`. |
| 422 | `{"detail": "text"}` | A value is refused by a rule; the text names it, for example `Unknown lane 'Nowhere'. Lanes: Backlog, In Progress, Done`. |
| 422 | `{"detail": [{"type": "missing", "loc": ["body", "title"], "msg": "Field required"}]}` | The request does not fit the shape: a missing field, a wrong type, a value out of range, a key that does not exist (`extra_forbidden`). `loc` says where, `msg` what; the value you sent is not repeated. |
| 429 | `{"detail": "..."}` | Two requests of the kind too close together (the heartbeat of a guard has a minimum spacing). |
| 502 | `{"detail": "..."}` | A call the application made for you (for example to an LLM provider, when you refresh its models) could not be done. |
| 503 | `{"detail": "..."}` | The server cannot take the request now (for example too many open event streams). |

## A program's rules of thumb

- **401** is a problem of the token or of the configuration: do not retry; fix it.
- **403** is a problem of rights or of the origin: do not retry.
- **404** and **422** are problems of the request: fix the request.
- **409** is a problem of the **state**. It may go away: a run ends, a queue moves, the emergency stop is switched off. Read the `code` or the text, wait and ask again, or stop the run first.
- **202** is a success: the start is queued; poll the run ([Pipelines, runs and executions](api-runs.md)).
- **5xx** and **429** may be tried again later, with waiting.

## Errors of the MCP server

The MCP server answers with HTTP status 200 and puts the error inside the JSON-RPC answer. A tool that fails has `"isError": true` and its text in `content`, for example `Error executing tool get_processing_results: Artifact not found`; an unknown tool is `Unknown tool: NAME`. A missing or wrong argument is a text that names it (`Field required`). The gate in front of the server answers 401 as above. See [The MCP server](api-mcp.md).

## Related pages

[Getting in: tokens and checks](api-access.md); [Starting a pipeline](pipelines-starting.md), "Messages that refuse a start".
