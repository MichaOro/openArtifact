---
id: node-github-tool
title: GitHub MCP
summary: The GitHub MCP tool gives an agent GitHub's own MCP server (issues, pull requests, files, branches), held to reading until Allow writes is on; the credential, which tools to include, how the repository is read or fixed on the node, the search budget, what comes back and the typical messages.
order: 1280
since: 0.1.0
tags: [agent tools, agent mcp, github, mcp, issues, pull requests, allow writes, token, repository, owner, rate limit, search budget]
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
| Local copy | `local_copy` | on or off | on | Advanced | On: file reads and code searches come from a copy of the repository that exists for this run only. Off: every call goes to GitHub. |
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

The agent sees the tools of GitHub's server, each with its **own name, description and parameters**; the node adds nothing. The server has about forty tools and each of them is described to the model with **every** request, so choose **Tools to include: selected** and list the few the agent needs. The names are GitHub's (for example `get_file_contents`, `list_issues`, `get_issue`); two tool nodes that offer the same name get the name of their node in front. The node adds one tool, `find_files`, and answers file reads and code searches from a copy of the repository: see [reading code from a local copy](node-github-tool-copy.md).

## Reading and writing

**Allow writes** is off by default. Then two things hold the agent to reading: the connection tells GitHub's server to offer **reading tools only** (the header `X-MCP-Readonly: true`), and the node also leaves out every tool the server announces as one that changes something. A tool you name under **Tools** that is left out is not an error: the step says `Tool Hub: create_issue not offered (it changes something and Allow writes is off)`. With **Allow writes** on, the agent may also create and change issues, comments and more. In a [dry run](agent-tools-writes.md) a tool that is not announced as read only is not called.

## Which repository the agent works on

Most tools of GitHub's server take an **owner** and a **repo**, each a single name. The agent is told which repository to use in its prompt (a card field works well: `${card.repository}`, see [Variables and references](variables-and-references.md)). The tool does not insist on the exact form. It reads what an agent plausibly writes and says in the answer what it changed:

| The agent wrote | The tool reads |
|---|---|
| `owner: MichaOro`, `repo: openArtifact` | as written, no note |
| `owner: MichaOro/openArtifact` | owner `MichaOro`, repo `openArtifact` |
| `repo: MichaOro/openArtifact` | the same |
| `https://github.com/MichaOro/openArtifact`, also with `.git`, a trailing slash or a path after the name | owner and repo from the address |
| only `repo: openArtifact` | the owner is the owner of the token (the login of its user) |
| an address of another site, or a name GitHub does not allow | no call: the answer says what was not understood and shows `MichaOro/openArtifact` as the form that works |

The answer starts with the note, for example `Read as owner MichaOro, repo openArtifact.`, only when something was changed. A repository that does not exist, or that the token cannot see, is answered with one sentence (`The repository MichaOro/nothing was not found, or the token cannot see it. ...`), never with a failure of the run: the agent can report it as an open point.

The call and its answer, for an agent that wrote the owner and the name in one field:

```json expected=github-tool-split-call
{"owner": "MichaOro/openArtifact", "path": "README.md"}
```

```text expected=github-tool-split-result
Read as owner MichaOro, repo openArtifact.
MichaOro/openArtifact:README.md
```

## Fix the repository on the node

The settings **Owner** and **Repository** are empty by default: the action stays generic and the agent names the repository. Fill them when the agent must work on one repository only. **Repository** may be `owner/name`, a name, or an address; **Owner** fills what is missing. Both may point at a field of the card (`${card.repository}`), so one pipeline serves every card.

With a repository set the tools are **bound** to it:

- `owner` and `repo` are no longer in the parameters the model is told, and the description of the tool says which repository it works on. Whatever the model passes for them is not used: it cannot read another repository.
- The searches of code, issues, pull requests and commits get the repository in their query (`repo:MichaOro/openArtifact`); a `repo:`, `org:` or `user:` the model wrote there is taken out. Searches for repositories and users are not changed: they look for repositories, not inside one.
- If the card has no such field or the field is empty, the node stays bound and every tool answers that the repository is not set on this card (and the step carries the same note). It never falls back to what the model writes.

```text setting=github-tool.repository
MichaOro/openArtifact
```

The model is then offered `get_file_contents` with the parameters:

```json expected=github-tool-bound-parameters
["path"]
```

## The search budget

GitHub allows 9 code searches and 30 other searches a minute for **one token**, whoever uses it (docs.github.com, *Rate limits for the REST API*). An agent that searches in a loop runs into it within seconds. The node therefore counts the searches of each token, for **all runs together** while the application runs (the counter is kept in memory and starts again with the application):

- **Code searches** (`search_code`): 6 a minute. **Other searches** (every other tool whose name starts with `search_`, for example issues, pull requests, repositories, users): 20 a minute. Both are Advanced settings of the node, 1 to 600; GitHub's own numbers are 9 and 30, so the defaults leave room.
- A search over the budget is **not sent**. The tool answers at once and the agent goes on with other work. Nothing waits.
- When GitHub itself says `rate limit exceeded ... Retry after 27-46s`, the answer becomes the same kind of sentence with the longer number, and the searches of that kind are answered at once until then.

```text expected=github-tool-budget
Search budget used up, available again in 60 s. Do not repeat this call now: use other tools (for example read files directly) or continue with other work.
```

The number of seconds is the real wait (this example shows the first second). The answer is a sentence to act on, not a failure: the step does not count it as a failed call. Searches answered from the [local copy](node-github-tool-copy.md) are not counted.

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
| `Read as owner MichaOro, repo openArtifact.` | Not an error: the agent wrote owner and name in one field or gave an address, and the tool read it. | Nothing to do. Write the repository as `owner/name` in the prompt to save the correction. |
| `The repository MichaOro/nothing was not found, or the token cannot see it.` | The name is wrong, or the repository is private and the token has no access. | Check the name and the token's rights. |
| `The tool needs the owner of the repository "openArtifact" and could not find the owner of the token.` | Only a name was given and the server did not tell whose token it is. | Write `owner/name`, or set **Owner** on the node. |
| `Search budget used up, available again in 38 s.` | The searches of the last minute are used up (see above). | Nothing: the agent goes on. Raise the number only if GitHub allows it. |
| `GitHub's rate limit is used up, available again in 5 s.` | GitHub refused a call that is not a search. | The same. |
| `The repository of this node comes from the card and could not be read (...)` or `... is empty on this card` | **Repository** names a card field that the card lacks or leaves empty. | Fill the field or fix the reference. |

## Limits

**Timeout (seconds)**: 1 to 300, default 60. **Code searches per minute** and **Other searches per minute**: 1 to 600, default 6 and 20. At most 200 names under **Tools**. The model reads at most 16 KiB of a tool result.

## Related

[Agent tools](agent-tools.md) · [MCP Client](node-mcp-tool.md) · [GitHub](node-github.md) · [Reading and writing tools](agent-tools-writes.md)
