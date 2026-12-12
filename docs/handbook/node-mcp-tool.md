---
id: node-mcp-tool
title: MCP Client
summary: The MCP Client tool gives an agent the tools of any remote MCP server; the endpoint, the token, which tools to include, the Read tools only switch, names, what comes back and the typical messages.
order: 1270
since: 0.1.0
tags: [agent tools, agent mcp, mcp, model context protocol, server, endpoint, token, read only]
---

# MCP Client

The **MCP Client** (group **Agent MCP**, stored as the kind `mcp_tool`) connects an [agent](agent-tools.md) to a remote **MCP server**. MCP, the Model Context Protocol, is a standard way for a service to offer tools to an agent: a list of tools, each with a name, a description and parameters. The node connects to the server when the agent's step starts, reads its tools and offers them to the model; every call goes to the server. The tools are the server's: one node can give the agent many tools.

## When to use it

- Use it when a service offers an MCP server and you want its tools as they are: an issue tracker, a search, a knowledge base.
- Use [GitHub MCP](node-github-tool.md) for GitHub: it knows the address and the read-only protection.
- Use a tool of the groups **Agent tools** when you can describe the function yourself ([Which tool for which job](agent-tools-which.md)); a function of your own is smaller and safer than a whole server.
- The server is a program of someone else. What it offers and does is its own: choose **Tools to include** and **Read tools only** with care.

## Before you start

You need the **Endpoint**: the address of the server, for the transport called *Streamable HTTP* (an `http` or `https` address, no user name or password in it). Most servers want a token: store it as a secret and write its name in **Token secret**; it is sent as `Authorization: Bearer ...` and never appears in a step or in what the model reads. An empty name sends no token. A server in your own network needs the switch **Private network** on the node **and** the operator's permission for tools (`OPENARTIFACT_LLM_ALLOW_PRIVATE_NETWORKS`); the address of a cloud metadata service is always refused ([The guard of outgoing requests](integration-nodes-outgoing-guard.md)).

## Settings, ports and result

<!-- node-reference: mcp_tool -->
Found in the + menu under Agent MCP.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Tool name | `tool_name` | text, up to 64 characters | empty | Core | The name the model calls it by (letters, digits, \_ and -). Empty: the node's name. |
| Description | `description` | text, several lines, up to the [content length](references-limits.md) | empty | Core | Tells the model what the tool does and when to use it. The server's tools keep their own names and descriptions. |
| Endpoint | `url` | text, up to 500 characters | empty | Core | The Streamable HTTP address of the MCP server. GitHub: https://api.githubcopilot.com/mcp/ |
| Token secret | `secret` | text, up to 64 characters | empty | Core | The name of a stored secret, sent as 'Authorization: Bearer'. Empty: no token. |
| Private network | `allow_private` | on or off | off | Core | The address is on a private or local network. Counts only when the operator allows it too (OPENARTIFACT_LLM_ALLOW_PRIVATE_NETWORKS). |
| Read tools only | `read_only` | on or off | off | Optional | On: the agent gets only the tools the server marks as read only; a tool without that mark is held back as one that may change something. |
| Tools to include | `tools_mode` | choice: `all`, `selected`, `all_except` | all | Core | all: every tool of the server. selected: only the tools listed below. all_except: all but those. |
| Tools | `tool_names` | text, several lines, up to 10000 characters | empty | Core | One tool name of the server per line, for 'selected' and 'all_except'. |
| Timeout (seconds) | `timeout_seconds` | whole number, 1 to 300 | 60 | Core | — |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.

**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Output | Tool (drawn at the top) | `tool` | always |

**Result**

- The node leaves no result for later nodes.
<!-- /node-reference -->

## What the agent sees

The agent sees every tool the server lists (after **Tools to include**), with the **server's own name, description and parameters**. The setting **Description** of the node is not part of what the model reads: the server's descriptions are. Two tool nodes that offer a tool of the same name get the name of their node in front (`Tracker_get_issue`), so the model can tell them apart.

**Tools to include**: `all` offers every tool; `selected` only the tools you list under **Tools** (one name per line); `all_except` all but the listed ones. Every tool is described to the model with every request: a short list saves tokens and keeps the model from wandering. A name the server does not have is no error: the step says so.

## Reading and writing

The node cannot know what a tool does. **Read tools only** offers only the tools the server **announces as read only** (the MCP hint `readOnlyHint`); a tool without that announcement is held back, because it may change something. Without the switch every tool is offered. In a [dry run](agent-tools-writes.md) a tool that is not announced as read only is not called: the model reads `Dry run: NAME was not executed, it changes something. Go on as if it had worked.`

## What comes back

The text the server returns. A failure of the tool is a text that starts with `Error: `, and the step does not fail. An embedded file is read as text; an image or other binary content is a short note such as `[image]`. One answer is read up to 4 MiB; the model reads it up to the **Tool result limit** of the agent (100000 characters unless set).

## Example: read an issue

The server is a small tracker with the tools `get_issue`, `list_issues`, `create_issue` and one that always fails. The settings of the node **Tracker**:

```text setting=mcp.url
https://tracker.example.org/mcp
```

```text setting=mcp.secret
TRACKER_TOKEN
```

The switch **Read tools only** is on. The agent has this prompt:

```text setting=mcp.prompt
Read issue 7 and answer with its title.
```

The test replaces the server by a stand-in on this machine. The model is offered the two tools that read, with the descriptions of the server:

```json expected=mcp-offered
[
  {"name": "get_issue", "description": "Read one issue by its number."},
  {"name": "list_issues", "description": "List the issues."}
]
```

```json expected=mcp-call
{"number": 7}
```

```text expected=mcp-result
Issue 7: Login is broken
```

The model then tries `create_issue`. It was not offered, so the answer it reads is:

```text expected=mcp-held-back
Error: there is no tool named create_issue
```

## Typical mistakes

The rows with `Tool Tracker:` are the reason of a step that failed before the model was asked; the others are answers the model reads.

| What you see | Why | Cure |
|--------------|-----|------|
| `Tool Tracker: The MCP Client has no endpoint` | **Endpoint** is empty. | Write the address. |
| `Tool Tracker: The MCP server refused the token (HTTP 401)` | The token is wrong or missing. Also HTTP 403. | Store the right token and name it in **Token secret**. |
| `Tool Tracker: The address is not allowed (private network address)` | The server is on a private address and **Private network** or the operator's permission is missing. | See "Before you start". |
| `Tool Tracker: The MCP server could not be reached (the connection failed); tried again 4 times` | No server answers at the address, also after four more tries over about half a minute. Also `(HTTP 502)` and so on, or `timeout`. | Check the address and the server. |
| `The address must be an http or https URL with a host` | The editor refuses the **Endpoint** when you save: it is not an `http` or `https` address. | Write a full address. |
| `Note: Tool Tracker: the server has no tool named nothing` | A name under **Tools** is not on the server (the step passes; this note stands in its reason). | Correct the name. |
| `Error: there is no tool named create_issue` | The model called a tool that was not offered (not selected, or held back by **Read tools only**). | Offer it, if the agent should use it. |
| `Error: Error executing tool explode` | The tool failed on the server. | Read the server's message in the text, if it gave one. |

## Limits

**Timeout (seconds)**: 1 to 300, default 60; it covers the connection and every call. The list of tools is read up to 20 pages. At most 200 names under **Tools**.

## Related

[Agent tools](agent-tools.md) · [GitHub MCP](node-github-tool.md) · [OpenArtifact MCP](node-openartifact-tool.md) · [Reading and writing tools](agent-tools-writes.md)
