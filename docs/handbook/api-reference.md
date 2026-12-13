---
id: api-reference
title: The full reference and other resources
summary: Where the generated reference of every route lives (the OpenAPI document and the interactive page), how to read it, and what else exists under /api/v1 beyond cards and runs - agents, providers, guards, states, labels, settings and more.
order: 2050
since: 0.1.0
tags: [openapi, swagger, reference, docs, api/docs, openapi.json, routes, schema, resources]
---

# The full reference and other resources

The pages of this chapter explain the calls most programs need. The application also describes **every** route itself, so the complete list with every field is always the one of your version.

## The generated reference

| What | Where | Notes |
|------|-------|-------|
| The OpenAPI document | `/openapi.json` | The machine-readable description of every route: paths, methods, parameters, bodies, answers and the statuses each route can give. Tools that make clients, tests or documentation read it. |
| The interactive page | `/api/docs` | A page (Swagger UI) where you read the routes and try them. Its button **Authorize** takes the token. |

- Both are **behind the same gate** as the rest: send the token ([Getting in](api-access.md)); a browser signed in reads them too.
- The interactive page loads its scripts and styles from a public content network (`cdn.jsdelivr.net`), the only outside address the application uses for a page. Without internet access it stays empty; `/openapi.json` works anyway. The operator can switch the page off with `OPENARTIFACT_DOCS_ENABLED=false`: it then does not exist (404), and the OpenAPI document stays.
- The document describes the browser interface and the integration interface. The routes under `/api/v1` are tagged **integration API**. The pages of the application (HTML) are not part of it.
- The document names the statuses a route can answer with, in the shape of [Errors and status codes](api-errors.md).

To read the routes of the integration interface only, filter the paths that start with `/api/v1`:

```
curl -s -H "Authorization: Bearer $TOKEN" $OA/openapi.json
```

## What else exists under /api/v1

Everything listed here follows the rules of [Getting in](api-access.md) and [Errors and status codes](api-errors.md). Some calls are for the **operator** only (the environment token or a signed-in browser): storing secrets, changing providers and credentials, and several settings. An access token gets 403 there.

| Path | What it is |
|------|------------|
| `/api/v1/artifacts`, `/lanes`, `/states`, `/labels`, `/sort`, `/lane-header`, `/artifact-fields` | The board: cards, lanes, the state field, labels, the sort rules, what lane headers show, and the fields every card has ([Cards, lanes and comments](api-cards.md)). |
| `/api/v1/pipelines`, `/executions`, `/graphs/{ref}/dry-run` | Pipelines, runs and executions ([Pipelines, runs and executions](api-runs.md)). `/pipelines/{ref}/neighbours` and `/actions/{ref}/neighbours` show what leads to and from every node. |
| `/api/v1/pipelines/{ref}/observe` | The observe mode of a pipeline: read it, set it in the draft, observe again, release ([Dry run and observe mode](pipelines-dry-run.md)). |
| `/api/v1/agents`, `/api/v1/providers` | Agents (create, draft, publish, versions, rollback, preview) and LLM providers with their models ([Agents and artificial intelligence](agents.md), [LLM providers and models](llm-providers.md)). |
| `/api/v1/guards`, `/guard-attachments` | The guard library and where guards are attached and switched on. |
| `/api/v1/tags` | The tags of the management pages, one pool per page (`/api/v1/tags/agents`, `guards`, `pipelines`, `actions`): list with how many elements carry each, add, rename, delete. The lists of agents and guards filter by `tag` (every one given), `status` (`published`, `unpublished`) and `q`, and order by `sort`. |
| `/api/v1/executions/{id}/heartbeat` | A running execution says it still makes progress (a guard that watches for stalls reads it); at most one call per minimum spacing, else 429. |
| `/api/v1/notifications` | Shows a short, temporary notice on the pages that are open. Nothing is stored. |
| `/api/v1/secrets` | Names and dates of the stored secrets (never values), and create, replace and delete by name. Operator only for the changes. |
| `/api/v1/settings/...` | Personal settings, retention, run limits, the emergency stop, storage and the runtimes for external agents. |
| `/api/v1/ui-layouts/{kind}/{name}` | The saved layout of a window. |

The browser interface under `/api` has more routes (for the pages: editors, events, sessions). A script that depends on them breaks when a page changes; use `/api/v1` and the MCP server for programs.

## The assistant is not in the reference for programs

The routes of the assistant (`/api/assistant/...`) are not part of the integration interface and are refused when a request carries a bearer token ([The application assistant](assistant.md)).

## Related pages

[REST API and MCP](api.md); [The MCP server](api-mcp.md).
