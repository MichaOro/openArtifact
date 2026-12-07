---
id: security-credential-types
title: Credential types
summary: The types of external credentials (GitHub token, Tavily, OpenRouter, OpenAI-compatible, PostgreSQL, bearer token, MCP, generic, Keenable) with their fields, whether a test exists, and which node, tool or provider uses which type and how it picks the credential.
order: 2120
since: 0.1.0
tags: [credentials, types, github, tavily, openrouter, openai, postgres, bearer, mcp, keenable, provider]
---

# Credential types

A **type** says what a credential is made of and which consumers it fits. It decides which fields the window shows and whether **Test connection** exists. The type is chosen when the credential is made and cannot be changed afterwards; to change it, make a new credential and delete the old one.

Every external credential has one secret field (stored encrypted, never shown again) and, for some types, plain **settings** next to it (an address). The settings are shown again when you edit the credential.

## The types

| Type (stored id) | Fields | Test | Used by |
|------------------|--------|------|---------|
| **GitHub access token** (`github_pat`) | **Token** (secret); **GitHub server** (optional: empty is github.com, for GitHub Enterprise `https://HOST/api/v3`) | yes | GitHub node, GitHub MCP tool, MCP Client tool, git credential of an external coding agent |
| **Tavily API key** (`tavily_api_key`) | **API key** (secret) | yes | Tavily Search tool |
| **OpenRouter API key** (`openrouter_api_key`) | **API key** (secret) | yes | an OpenRouter provider |
| **OpenAI-compatible API key** (`openai_compatible_api_key`) | **API key** (secret); **Address (for the test)** (optional, `https://llm.example/v1`) | yes | a provider with an OpenAI-compatible endpoint |
| **PostgreSQL connection** (`postgres_connection`) | **Connection URL** (secret, `postgresql://user:password@host:5432/database`) | yes | Postgres node, Postgres Tool |
| **Bearer token** (`bearer_token`) | **Token** (secret) | no | HTTP request node, MCP Client tool |
| **MCP authentication** (`mcp_auth`) | **Token** (secret) | no | MCP Client tool: the token an MCP server expects |
| **Generic API key** (`generic_api_key`) | **Value** (secret) | no | any other secret: HTTP request, Execute Command and its tool, GitHub, Postgres, MCP Client tool, provider |
| **Keenable API key** (`keenable`) | **API key** (secret) | no | Keenable Search tool (the node also works without a key, on the free keyless access of the service) |

A secret made without this page (through the older `/api/secrets` interface of the application) shows up as a **Generic API key**.

The types **API access token** and **MCP access token** are not here: they are the internal credentials of the other tab ([Sign-in and access](security-access.md)).

The **Address** of a type is only used for the test of the key (OpenAI-compatible) or as the server the token is sent to (GitHub); the base address of an OpenAI-compatible provider is set in the provider itself ([Adding a provider](llm-providers-setup.md)). A **GitHub access token** is only sent to the host of its own **GitHub server** (github.com when the field is empty).

## How a node, a tool or a provider chooses a credential

There are four ways, and a page about a node says which one it uses.

| Way | Where | What you do |
|-----|-------|-------------|
| A **credential field** | **Credential** of the GitHub node and the GitHub MCP tool, **Git credential** of an external coding agent, **Credential** of the Tavily Search and Keenable Search tools | Choose the credential from the list. It offers only the types that fit (`github_pat`, `tavily_api_key`, `keenable`). **Create new credential** opens the window of this page. |
| The **name** of a credential | **Connection secret** of the Postgres node and the Postgres Tool, **Token secret** of the MCP Client tool, **Model key secret** of an external agent, **Secret with the API key** of a provider | Write the name. Any stored name is accepted; the node does not check the type. A name that does not exist fails the node with `Secret NAME does not exist`. |
| A list of names | **Secrets** of the Execute Command node and the Execute Command Tool | One name per line. Each becomes an environment variable of that name inside the container ([Execute Command](node-code.md)). |
| A **reference** | **URL** (path and query), **Headers** and **Body** of the HTTP request node | Write `${secret:NAME}` in the text ([Secrets in references](security-secret-references.md)). |

The Code node ([The Code node](code-node.md)) takes no secrets at all.

## Credentials made by the application

The **Internal** tab lists credentials OpenArtifact makes itself: the types **API access token** (opens the browser API, the integration API and the MCP server) and **MCP access token** (opens the MCP server only). They are described in [Sign-in and access](security-access.md). They are never a secret a node can read.

## Typical mistakes

| What you see | Why | Cure |
|--------------|-----|------|
| `Unknown credential type: ...` | The API was called with a type id that does not exist. | Use an id of the table. |
| `Field base_url: an address starts with http:// or https://` | The address of the type has another start. | Write the full address. |
| `Field base_url: an address has no user name or password` | The address contains `user:password@`. | Put the secret into the value field, not into the address. |
| `Field x: not a field of GitHub access token` | A call named a field the type does not have. | Use the fields of the table. |
| `There is no connection test for Bearer token` | **Test connection** on a type without a test. | None needed: use the credential in the node. |

## Limits

- Nine external types exist. A new type is a change of the application, not a setting.
- A type fits its consumers by the table; a name field does not check the type, so a name can point at a credential of the wrong kind. The node then fails at its own check (for example `The connection URL must look like postgresql://user:password@host/db`).

## Related pages

[The credentials page](security-credentials.md), [GitHub](node-github.md), [Postgres](node-postgres.md), [HTTP request](node-http.md), [Adding a provider](llm-providers-setup.md).
