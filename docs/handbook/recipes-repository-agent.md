---
id: recipes-repository-agent
title: "Recipe: an agent that looks into a repository"
summary: Give an agent the GitHub MCP tool held to reading, let it read the readme, the newest commits and the open issues of a repository by itself, and write its summary as a comment on the card.
order: 2370
since: 0.1.0
tags: [recipe, agent, github, mcp, repository, read only, summary, comment]
---

# Recipe: an agent that looks into a repository

## Problem

You want to know where a repository stands: what it is for, what changed lately and what is open. You do not know in advance which files or lists are worth reading, so a fixed chain of nodes does not fit; the agent decides what to look at. It may only read: nothing it does may change the repository.

## Wanted result

After one start the card has a comment with a summary of at most five lines. The step of the agent shows which tools it called and what each returned. No issue, comment or file was created on GitHub.

## Prerequisites

- A **credential** of the type GitHub access token, named `GITHUB_TOKEN`: **Settings > Credentials** ([GitHub](node-github.md), section "Before you start"). What the token may do on GitHub is what the agent may do: give it a token that can **read** the repository, no more.
- A model provider with a default model ([LLM providers and models](llm-providers.md)). The agent names no model.
- The agent **Scout**, published (the settings are below).
- The instance must reach GitHub's MCP server, `https://api.githubcopilot.com/mcp/`. The address is fixed in the tool.

## Nodes used

| Node | Page | What it does here |
|------|------|-------------------|
| Agent | [The Agent node](node-agent.md) | reads, decides which tool to call next, writes the summary |
| GitHub MCP | [GitHub MCP](node-github-tool.md) | gives the agent GitHub's own tools, held to reading |
| Artifact | [Comments and card fields](passing-data-card.md) | writes the summary as a comment |

## The pipeline

One action definition **Inspect** with one input, the repository. The tool node is not in the flow of the action: it hangs under the agent, on its port **Tools** ([Agent tools](agent-tools.md)):

```text example=look
Trigger.out -> Look.in
Hub.tool -> Look.tools
Look.pass -> Note.in
Note.pass -> Output.pass
```

A pipeline with one stage and one action that runs **Inspect** (see [Getting started](getting-started.md)):

```text example=look-pipeline
Trigger.out -> Survey.start
Survey.start -> Inspect.in
Inspect.pass -> Survey.end
Survey.end -> Complete.in
```

## Full configuration

### The agent Scout

Make it under **Pipeline > Agents** and publish it ([The agents page and the agent editor](agents-definitions.md)). One input, the repository as `owner/name`:

```json setting=look.Scout.inputs
[
  {"name": "repository", "type": "string", "required": true}
]
```

```text setting=look.Scout.system_prompt
You look into software repositories with the tools you are given. You only read. Name no file you did not open.
```

```text setting=look.Scout.user_prompt
Look into the repository ${input.repository}. Read its README.md, list its newest commits and its open issues. Then write a summary of at most five lines: what the project does, what changed lately and what is open.
```

The agent may make at most 8 requests to its model in one run (**Max iterations**, on the tab **Runtime & Limits**; [The loop of an agent](agents-loop.md)):

```json setting=look.Scout.max_iterations
8
```

### Definition Inspect

The **Trigger** has one required input:

```json setting=look.Trigger.inputs
[
  {"name": "repository", "type": "text", "required": true}
]
```

**Look** (Agent). The setting **Agent** is **Scout**; the setting **Inputs** hands the repository on:

```text setting=look.Look.inputs
repository = ${input.repository}
```

**Hub** (GitHub MCP). **Allow writes** stays off. **Tools to include** is **selected**, so that the model is offered three tools and not the forty the server has:

```text setting=look.Hub.secret
GITHUB_TOKEN
```

```text setting=look.Hub.tools_mode
selected
```

```text setting=look.Hub.tool_names
get_file_contents
list_commits
list_issues
```

**Note** (Artifact): resource **Comment**, operation **Add comment**:

```text setting=look.Note.operation
Add comment
```

```text setting=look.Note.text
${(Look).output}
```

### Pipeline

```json setting=look-pipeline.Inspect.input_values
{"repository": "acme/tool"}
```

## Example values

The repository is `acme/tool`. The test replaces GitHub's MCP server by a stand-in with the tools `get_file_contents`, `list_commits`, `list_issues` and `create_issue`, and the model by a script. The README is `# Tool`, a line about sorting photos by date, and `Run: tool sort DIR`. The model first calls the three tools at once, then answers:

```text example=look-answer app
Tool is a command line tool that sorts photos by date.
Lately: a sort command was added and the date of photos without a camera clock was fixed.
Open: sort fails on empty folders (1); PNG support is asked for (2).
```

## Expected result

The model was offered exactly three tools, with the names GitHub's server gives them, and the connection told the server to offer reading tools only (the header `X-MCP-Readonly: true`):

```json example=look-offered app
["get_file_contents", "list_commits", "list_issues"]
```

The step of the agent shows the three calls the model made in its first round, with their arguments:

```json example=look-calls app
[
  {"tool": "get_file_contents", "arguments": {"owner": "acme", "repo": "tool", "path": "README.md"}},
  {"tool": "list_commits", "arguments": {"owner": "acme", "repo": "tool"}},
  {"tool": "list_issues", "arguments": {"owner": "acme", "repo": "tool", "state": "open"}}
]
```

and the answer of the third:

```text example=look-issues app
1 Sort fails on empty folders (open)
2 Support PNG (open)
```

The comment on the card is the answer of the agent:

```text expected=look comments
Tool is a command line tool that sorts photos by date.
Lately: a sort command was added and the date of photos without a camera clock was fixed.
Open: sort fails on empty folders (1); PNG support is asked for (2).
```

## When it fails

The note of a failed run reads `"Inspect" failed: ` and the reason of the step ([Failures and their kinds](execution-nodes-failures.md)). Each message below was produced by the test of this page.

| What you see | Cause | What to do |
|--------------|-------|------------|
| `Secret GITHUB_TOKEN does not exist` | The credential is not stored under that name. | Store it, or write its real name in **Credential**. |
| `Tool Hub: The MCP server refused the token (HTTP 401)` | GitHub's server did not accept the token. | Make a new token and store it in the credential. |
| `Note: Tool Hub: create_issue not offered (it changes something and Allow writes is off)` | The list **Tools** names a tool that changes something. The run still passes; the model was not offered the tool. | Remove the name, or turn on **Allow writes** if the agent is meant to write. |
| `Note: Tool Hub: the server has no tool named get_file_content` | A name in **Tools** is misspelled. The run passes without that tool. | Correct the name. |
| `Error: there is no tool named create_issue` (the answer the model reads) | The model called a tool it was not offered. It goes on from this answer. | None needed. |

The agent stops at its limit of 8 requests. What then happens depends on **On limit**: by default (`wrap_up`) the agent makes one more request without tools and the step passes with a note that the answer may be incomplete; with `fail` the step fails ([The loop of an agent](agents-loop.md)). The step that passed after its limit carries the note `Note: the limit of 8 iterations was reached: this answer was written without tools from what the agent had found by then and may be incomplete`.

## Another way

**A GitHub node for each read.** When you know what to read, three **GitHub** nodes (**Get file**, **List issues** and **List pull requests** or the commits) give the same facts with no model call and the same result every time ([GitHub, reading operations](node-github-read.md)); an agent that only writes the summary then gets the facts in its prompt. This is better when the reads never change. The agent with the tool is better when what to read depends on what it finds, for example a file that a commit message names.

**Allow writes.** With **Allow writes** on, the same tool lets the agent create issues and comments. Do that only with a token that has no more rights than the task needs, and read [Agent tools that write](agent-tools-writes.md) first.

**An external coding agent.** The agent can run as **Claude Code** or **OpenCode** instead ([External coding agents](agents-external.md)). Such an agent clones the repository and reads its files itself, which is the better way for a question about code that a list of commits does not answer. It needs what the internal agent does not: a **runner** (an instance without one answers `External agents run in a job of the runner: this instance runs without one (OPENARTIFACT_CODE_RUNTIME=unsandboxed), so Claude Code and OpenCode cannot run here`), the program installed there, a stored key of a model provider, and, for a repository that is not public, a GitHub credential for git. It does not use tool nodes. This recipe does not run one, because a test cannot start a runner job.

## Related pages

[Agent tools](agent-tools.md), [GitHub MCP](node-github-tool.md), [Agents and artificial intelligence](agents.md), [Worked examples and solution recipes](recipes.md).
