---
id: node-github-tool
title: GitHub MCP
summary: The GitHub MCP tool gives an agent GitHub's own MCP server (issues, pull requests, files, branches), held to reading until Allow writes is on; the credential, which tools to include, what comes back and the typical messages.
order: 1280
since: 0.1.0
tags: [agent tools, agent mcp, github, mcp, issues, pull requests, allow writes, token]
---

# GitHub MCP

The **GitHub MCP** tool (group **Agent MCP**, stored as the kind `github_tool`) lets an [agent](agent-tools.md) work with GitHub through GitHub's own MCP server: read issues, pull requests, files and branches and, when you allow it, change them. It is an [MCP Client](node-mcp-tool.md) with the address of GitHub's server built in, a token from the credentials, and a protection that holds the connection to **reading** until you turn on **Allow writes**.

## When to use it

- Use it when the agent should **decide** what to look at on GitHub: read the issues of a repository, find the file that a bug is in, follow a pull request.
- Use the [GitHub](node-github.md) node when you know the call: one resource, one operation, the values from the run. It is simpler, cheaper and the same every time.
- Use the [MCP Client](node-mcp-tool.md) for another MCP server.
- An agent that only has to be told what is on a card needs neither: put the text in the prompt.

## Before you start

You need a **Credential** of the type GitHub access token (classic or fine-grained), kept in the credentials. **What the token may do on GitHub is what the agent may do**: give it a token with the rights of the task, not more. Without a token GitHub's server refuses the connection (`Tool Hub: The MCP server refused the token (HTTP 401)`). The address of the server is fixed (`https://api.githubcopilot.com/mcp/`); the node has no address setting.

## Settings, ports and result

<!-- node-reference: github_tool -->
This node lets an agent work with GitHub, the remote, on its own - issues, pull requests, files, branches - through GitHub's MCP server.

Found in the + menu under Agent MCP.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Credential | `secret` | credential of the type `github_pat` | empty | Core | A GitHub access token (classic or fine-grained), kept in the credentials. What the token may do on GitHub is what the agent may do. |
| Owner | `owner` | text, up to 200 characters | empty | Optional | Optional. With a repository set, the agent works on that repository only: it does not see owner and repo and cannot read another one. May point at a card field (${card.NAME}). Empty: the agent names the repository itself. May hold references. |
| Repository | `repository` | text, up to 500 characters | empty | Optional | Optional. The name, owner/name or the address of the repository; without an owner the owner of the token is taken. May point at a card field (${card.NAME}). Empty: the agent names the repository itself. May hold references. |
| Allow writes | `allow_write` | on or off | off | Optional | Off: the agent can only read (the connection is held to reading and the tools that change something are left out). On: it may also create and change issues, comments and more. |
| Tools to include | `tools_mode` | choice: `all`, `selected`, all except (`all_except`) | all | Optional | Every tool is described to the model with each request: fewer tools, a smaller prompt. Tools that change something stay out while Allow writes is off. |
| Tools | `tool_names` | text, several lines, up to 10000 characters | empty | Core | One tool name per line. A name the server does not have is no error, the step says so. Shown only when Tools to include is `selected`, all except (`all_except`). |
| Timeout (seconds) | `timeout_seconds` | whole number, 1 to 300 | 60 | Optional | — |
| Code searches per minute | `search_code_per_minute` | whole number, 1 to 600 | 6 | Advanced | How many code searches this node makes with one token in a minute, together with every other run that uses the token. GitHub allows 9. Over the number the tool answers at once, without a call, and says when it is free again. |
| Other searches per minute | `search_per_minute` | whole number, 1 to 600 | 20 | Advanced | The same for the other searches (issues, pull requests, repositories, users). GitHub allows 30. |
| Tool name | `tool_name` | text, up to 64 characters | empty | Optional | The name the model calls it by (letters, digits, \_ and -). Empty: the node's name. |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.

**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Output | Tool (drawn at the top) | `tool` | always |

**Result**

- The node leaves no result for later nodes.
<!-- /node-reference -->

## What the agent sees

The agent sees the tools of GitHub's server, each with its **own name, description and parameters**; the node adds nothing. The server has about forty tools and each of them is described to the model with **every** request, so choose **Tools to include: selected** and list the few the agent needs. The names are GitHub's (for example `get_file_contents`, `list_issues`, `get_issue`); two tool nodes that offer the same name get the name of their node in front.

## Reading and writing

**Allow writes** is off by default. Then two things hold the agent to reading: the connection tells GitHub's server to offer **reading tools only** (the header `X-MCP-Readonly: true`), and the node also leaves out every tool the server announces as one that changes something. A tool you name under **Tools** that is left out is not an error: the step says `Tool Hub: create_issue not offered (it changes something and Allow writes is off)`. With **Allow writes** on, the agent may also create and change issues, comments and more. In a [dry run](agent-tools-writes.md) a tool that is not announced as read only is not called.

## Example: read an issue, not write one

The test replaces GitHub's server by a stand-in with the tools `get_issue`, `list_issues`, `create_issue` and one that fails. The agent has this prompt, and the node **Hub** names two tools:

```text setting=github-tool.prompt
Read issue 7 of the tracker and answer with its title.
```

```text setting=github-tool.tool_names
get_issue
create_issue
```

With **Allow writes** off the model is offered only `get_issue`:

```json expected=github-tool-offered-read
["get_issue"]
```

The call and its answer:

```json expected=github-tool-call
{"number": 7}
```

```text expected=github-tool-result
Issue 7: Login is broken
```

The note of the step, which says that the second tool was left out:

```text expected=github-tool-note
Note: Tool Hub: create_issue not offered (it changes something and Allow writes is off)
```

With **Allow writes** on, both tools are offered and the connection is no longer held to reading:

```json expected=github-tool-offered-write
["get_issue", "create_issue"]
```

## Typical mistakes

The rows with `Tool Hub:` and the first row are the reason of a step that failed before the model was asked.

| What you see | Why | Cure |
|--------------|-----|------|
| `Secret GITHUB_TOKEN does not exist` | The chosen credential is not stored (also `Secret GITHUB_TOKEN is switched off`). | Store it again or choose another. |
| `Tool Hub: The MCP server refused the token (HTTP 401)` | No credential is chosen, or GitHub did not accept the token (expired, wrong). Also HTTP 403. | Choose a valid credential. |
| `Note: Tool Hub: create_issue not offered (it changes something and Allow writes is off)` | A listed tool changes something. | Turn **Allow writes** on, if the agent should write. |
| `Note: Tool Hub: the server has no tool named get_isue` | A name under **Tools** is not a tool of the server. | Correct the name. |
| `Error: there is no tool named create_issue` | The model called a tool that was not offered. | As above. |
| `Error: ...` from GitHub (not found, no permission) | GitHub refused the call; the text is its message. | Check the token's rights and the names in the call. |

## Limits

**Timeout (seconds)**: 1 to 300, default 60. At most 200 names under **Tools**. The model reads at most 16 KiB of a tool result.

## Related

[Agent tools](agent-tools.md) · [MCP Client](node-mcp-tool.md) · [GitHub](node-github.md) · [Reading and writing tools](agent-tools-writes.md)
