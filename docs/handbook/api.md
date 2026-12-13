---
id: api
title: REST API and MCP
summary: The three ways a program reaches OpenArtifact - the browser's own interface, the integration interface under /api/v1 and the MCP server at /mcp - what each is for, the words of the chapter and the pages about access, cards, runs, errors, the full reference and the MCP tools.
order: 2000
since: 0.1.0
tags: [api, rest, mcp, integration, token, bearer, openapi, curl, scripts, ci]
---

# REST API and MCP

Everything you do in the browser, a program can do too. This chapter is for people who write a script, a build job or an agent that talks to OpenArtifact: it says which door to use, how to get in, which calls exist for cards, pipelines and runs, what the errors look like, and how to connect an MCP client. The assistant of the application is a different thing and is explained in [The application assistant](assistant.md).

## Three doors

| Door | Address | For | Who may use it |
|------|---------|-----|----------------|
| **Browser interface** | `/api/...` (everything except `/api/v1`) | The pages of the application. It is what the browser calls. It **can change** with the pages, so a script should not depend on it. | A signed-in browser, or a bearer token. With no token configured it is open. |
| **Integration interface** | `/api/v1/...` | Scripts, build jobs and other systems: cards, comments, lanes, runs, executions, and more. Paths are stable and the cards are called **artifacts**. | **Bearer token only.** Without a token configured, every call is refused. |
| **MCP server** | `/mcp` | AI agents and MCP clients: the same board functions as tools, so a model can read and change cards. | Bearer token only. |

The integration interface and the MCP server do the same things for the same cards: both go through the same code as the browser. Use the integration interface when you know what to call. Use MCP when an AI client chooses the tools itself.

## Words of this chapter

| Word | Meaning |
|------|---------|
| Token, bearer token | A secret text sent in the header `Authorization: Bearer TOKEN`. |
| Environment token | The one token set at the start of the application (`OPENARTIFACT_API_TOKEN`). It may do everything. |
| Access token | A token you make in the application for one program (type **API access token** or **MCP access token**). It has a name. |
| Artifact, `ref` | The interface calls a card an artifact. `ref` in a path is its **number** (`12`) or its **id**. |
| Lane | A column of the board. In requests the field `status` holds the lane, by its title or id. |
| Run, execution | As in [Getting started](getting-started.md): the run is where a card is now, an execution is the record of one start. |

## The pages of this chapter

| Page | What it explains |
|------|------------------|
| [Getting in: tokens and checks](api-access.md) | The environment token, access tokens, open mode, the host check and the other checks of a request. |
| [Cards, lanes and comments](api-cards.md) | Create, read, change and delete artifacts, the lanes, comments, repeating a create safely. |
| [Pipelines, runs and executions](api-runs.md) | List pipelines, start and stop a run, read results and executions, dry runs, the queue. |
| [Errors and status codes](api-errors.md) | Every status with the exact body. |
| [The full reference and other resources](api-reference.md) | Where the generated reference is, and what else exists under `/api/v1`. |
| [The MCP server](api-mcp.md) | Connect a client; what the server does and does not do. |
| [The tools of the MCP server](api-mcp-tools.md) | Every tool, what it needs and whether it changes something. |

## I want to ...

| I want to ... | Page and section |
|---------------|------------------|
| call the interface from a script with a token | [Getting in](api-access.md), "Send the token" |
| make a token for one program | [Getting in](api-access.md), "Access tokens" |
| create a card, move it and comment on it | [Cards, lanes and comments](api-cards.md), "A card from start to finish" |
| start a pipeline on a card and wait for the result | [Pipelines, runs and executions](api-runs.md), "Start a run" |
| understand a 401, 403, 409 or 422 | [Errors and status codes](api-errors.md) |
| find every route with its fields | [The full reference](api-reference.md), "The generated reference" |
| connect an AI client | [The MCP server](api-mcp.md), "Connect a client" |
| know what a tool of the MCP server does | [The tools of the MCP server](api-mcp-tools.md) |

## Related pages

[Starting a pipeline](pipelines-starting.md) lists every way to start a run and the messages that refuse one; [OpenArtifact MCP](node-openartifact-tool.md) offers the same board tools to an agent inside a pipeline, without a token.
