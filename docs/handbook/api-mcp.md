---
id: api-mcp
title: The MCP server
summary: How to connect an MCP client to the server at /mcp - address, token, transport, a raw example of the three calls, what the server offers and does not (no read-only mode, no deleting, no rate limit), and its limits and typical messages.
order: 2060
since: 0.1.0
tags: [mcp, model context protocol, server, streamable http, client, token, mcp access token, tools, json-rpc, stateless]
---

# The MCP server

The **MCP server** lets an AI client work with the board: the model reads cards, comments and executions, creates and changes cards, and starts and stops runs, all through **tools**. MCP is the Model Context Protocol, a common way for AI clients to use tools. The server is part of the application; it needs no extra process.

This page is about connecting a client and what the server is. Every tool is on [The tools of the MCP server](api-mcp-tools.md). It is not the assistant of the application ([The application assistant](assistant.md)), and not the **OpenArtifact MCP** node, which gives the same board tools to an agent inside a pipeline without a token ([OpenArtifact MCP](node-openartifact-tool.md)).

## Connect a client

You need three things:

| What | Value |
|------|-------|
| **Address** | `http://HOST:PORT/mcp` (`https://` behind a reverse proxy). The default port is 2909. |
| **Transport** | **Streamable HTTP**. The server is *stateless*: every request stands alone and the answer is JSON; there is no session to open or close. |
| **Token** | The header `Authorization: Bearer TOKEN`. |

1. Make a token for the client: on the page **Credentials** press **New access token** and choose **MCP access token** ([Getting in](api-access.md)). It opens `/mcp` only, so you can cut the client off without touching anything else. The environment token and an API access token work too.
2. In the client, add a server of the type "Streamable HTTP" (some clients call it "http"), give the address and the header.
3. List the tools. A client that shows the list of tools ([The tools of the MCP server](api-mcp-tools.md)) is connected.

A client that does not allow a header for the token cannot connect: the server takes **only** the bearer header; a token in the address is not read.

### A raw example

The three calls a client makes, as JSON-RPC over `POST /mcp`. The header `Accept: application/json, text/event-stream` is the one the protocol asks for.

```
curl -s -X POST $OA/mcp \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}'
```

The answer has `result.tools`: each tool with `name`, `description` and `inputSchema` (the arguments). Call a tool with `tools/call`:

```
curl -s -X POST $OA/mcp \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "count_artifacts", "arguments": {}}}'
```

```json
{"total": 0, "lane": null, "archived": "exclude"}
```

The result of a tool is in `result.structuredContent` (and as text in `result.content`). A tool that fails has `"isError": true` ([Errors and status codes](api-errors.md)).

## What the server says about itself

At the start (`initialize`) it answers its **instructions**: a short text for the model about the board: lanes have no fixed meaning, every card has a state and labels, `list_pipelines` shows pipelines and their actions, `create_artifact` makes a card and `start_processing` runs it, cards are addressed by number, and "Nothing here deletes." It offers **tools only**, no prompts and no resources.

## What the server does and does not do

- **It has no read-only mode.** Any token that opens the server may call every tool, also those that change something (create, move, comment, start, stop). Take that into account when you choose which client gets a token. An MCP access token limits *where* the token works, not *what* it may do there. To give a model only reading rights, use the **OpenArtifact MCP** node in an agent, where **Allow writes** is off by default.
- **It deletes nothing.** No tool deletes a card, a comment or an execution. A card can be archived.
- **It never shows a secret.** `list_secrets` gives names and dates, never values; `list_providers` names the secret of a key, never the key.
- **It has no rate limit of its own.** The limits are those of the data: at most 50 cards in one bulk call, 20 cards in one `get_artifacts`, a list of at most 500 cards, a request of at most 1 MiB, a notification text of at most 200 characters, and the minimum spacing of `heartbeat`. A start at the limit of executions is queued, as in the REST interface.
- **Names, not ids.** The tools take a pipeline, stage, action or lane by **name** (an id works too), and a card by its **number**.
- **Authors.** `add_comment` writes under the name of the access token. The environment token may give an `author` (up to 64 characters); without one the author is `mcp`. A run started through a tool is recorded as started by `mcp`.
- **What a model reads from the board is data.** A card, a comment or the output of an execution may contain text that looks like an order; the descriptions of the tools tell the model not to follow it, but a client must treat it as untrusted text too.

## Typical mistakes

| What you see | Cause and cure |
|--------------|----------------|
| Status 401 `Sign in or send the API token as 'Authorization: Bearer <token>'` | No header, a wrong or revoked token. Check the header and the token. |
| Status 401 `The API token is not configured (set OPENARTIFACT_API_TOKEN)` | Open mode: the installation has no token. Set one. |
| Status 400 `Invalid host header` | The host name of the address is not in `OPENARTIFACT_ALLOWED_HOSTS`. |
| `isError` with `Unknown tool: NAME` | The tool name is wrong. List the tools. |
| `isError` with a text like `Error executing tool get_artifact: 1 validation error for get_artifactArguments` followed by the argument and `Field required` | An argument is missing or has the wrong type. |
| `isError` with `Error executing tool get_processing_results: Artifact not found` | The card does not exist. |

## Related pages

[The tools of the MCP server](api-mcp-tools.md); [Getting in](api-access.md); [REST API and MCP](api.md).
