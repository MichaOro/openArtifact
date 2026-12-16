---
id: agent-tools-runtime-external
title: Claude Code and OpenCode
summary: The two coding-agent runtimes (what they do on a repository, the settings, what the operator provides, what they cannot do, the messages when they cannot run and what the step records).
order: 1208
since: 0.1.0
tags: [agent runtimes, claude code, opencode, external agents, repository, branch, push, runner, operator, coding agent]
---

# Claude Code and OpenCode

**Claude Code** and **OpenCode** are coding-agent programs. When an agent uses one of them as its [runtime](agent-tools-runtime.md), OpenArtifact does not run the loop of tool calls itself. It hands the prompt to the program, which works on a **repository**: it reads and changes files with tools of its own, on a **new branch**, and may push that branch. The program runs in a **job of the runner**, in a container that exists for that run, never on the host and never in the container of the application.

This is a runtime for work on code. For a question that is answered in text, use the internal runtime.

## What works

- The **prompt** is filled in like the prompt of any agent (`${input.NAME}`, `${card.NAME}`), and the **system prompt**, when switched on, goes in front of it. Put what the agent is to work on into the prompt: it has no board tools.
- The run **clones** the **Repository** (`owner/repository` or a full `https` address), creates the branch `openartifact/run-` followed by the first 8 characters of the id of the execution and the first 6 of the node (or works on the branch you name in **Branch**: it continues that branch if it exists), works on it and, with **Push the new branch** on, pushes it. It never works on the **Base branch** itself (default `main`).
- The Repository, the Base branch, the Branch and the Target are none, fixed, taken from a card field (`${card.NAME}`) or from the run (`${input.NAME}`: an input of the agent that the pipeline maps from an earlier step, such as a branch that step created), so one agent works on the repository its card names. A card with an empty required field cannot be started. In the editor each setting is one row: its name at the top left, the source list and its value side by side.
- The **output** of the step is the final text of the program. The **data** of the step records `runtime`, `model`, `cli_version` (the version that ran), `git` (`branch`, `base`, `started_from`, `commit`, `pushed`, `created`, `head`, `changed_files`, `reason`) and `usage` (the turns and the cost the program reported).
- A [dry run](agent-tools-writes.md) does not clone, push or spend tokens: the step passes and its reason says what it would have done: `Dry run: would have run Claude Code`, with ` on the repository ...` and ` and push a new branch` (` and push the branch NAME (...)` with a **Branch**) when they are set.
- Commenting on a card or opening a pull request is the job of a [GitHub node](node-github.md) after the agent. The coding agent has no GitHub API access of its own.

## The settings

They are in the tab **Runtime & Limits** of the agent editor, and a node may override each of them.

| Setting (label) | Key | What it is |
|-----------------|-----|------------|
| **Runtime** | `runtime` | `OpenArtifact (internal)`, `Claude Code` or `OpenCode`. |
| **Provider** | `ext_provider` | Claude Code: `anthropic` or `anthropic-bearer`. OpenCode: `opencode` (free models without a key), `openrouter`, `anthropic`, `openai` or `openai-compatible`. The last of each is for [your own gateway](agents-external-gateway.md). |
| **Model** | `model` | Free text; suggestions are offered. Claude Code: a name or an alias such as `sonnet`. OpenCode: `provider/name`, for example `opencode/big-pickle`. Empty: the program's own default. |
| **Secret of the model key** | `ext_secret` | The **name** of a stored secret that holds the model key, never the key itself. Only API keys are accepted. Empty only for a free OpenCode model. |
| **Model server (gateway)** | `ext_gateway` | Optional: a plain address of a model server instead of the provider's own; `anthropic-bearer` and `openai-compatible` need it. |
| **Repository**, **Base branch** | `repo`, `base` | See above. Without a repository the run has no repository. |
| **Branch** | `branch` | The name of the branch the run works on and pushes: fixed, card field or run. Empty: the run makes a new branch with a name of its own. A branch that exists is continued: see [External coding agents](agents-external.md#name-the-branch). |
| **If the branch does not exist** | `branch_missing` | With a Branch: `create` it from the base branch (default) or fail the step. |
| **Target** | `target` | The branch the work goes back to: fixed, card field or run. The run fetches it with its whole history so that the agent can read the difference; nothing is pushed to it: see [The target of a branch](agents-external-target.md). |
| **Bring in the target first** | `bring_in` | With a Target: merge it into the branch before the program starts; the program resolves a conflict as your prompt says, and nothing is pushed while one is left. Needs a Branch and Push. See [Bring the target in](agents-external-target.md#bring-the-target-in). |
| **GitHub credential for git** | `git_secret` | A credential of the type GitHub access token. The run clones and pushes with it; it is sent only to the host of the credential's GitHub server. Empty: no token, enough for a public repository that is only read. |
| **Push the new branch** | `push` | Default yes. A run that pushes needs a repository and the git credential. |
| **Max turns** | `max_turns` | 1 to 200, empty: no limit; Claude Code only. OpenCode has no such limit; its time limit ends the run. |
| **Time limit of the run** | `timeout_seconds` | 1 to 3600 seconds, default 900. The runner has a hard limit of its own (1800 seconds unless the operator changes it). |
| **Ignore the repository's own settings** | `bare` | Default yes: the hooks, servers and plugins of the repository do not run. Switch off only for a repository you trust. |

The settings of the internal runtime (the provider of OpenArtifact, the iterations, the token budget, the answer format and so on) do **not** apply here. Saving them next to an external runtime is refused, naming the setting.

## What the operator has to provide

The program runs in a job of the runner, so the instance needs:

- **A runner.** With `OPENARTIFACT_CODE_RUNTIME=unsandboxed` (development) the coding agents cannot run at all.
- **The agent image and the network for agents.** The compose file of the installation brings the image and a network of their own for agent jobs. The model server and the download of the program need the network, so the operator must set `OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED=true`; it is a switch of its own that `OPENARTIFACT_CODE_NETWORK_ALLOWED` does not replace.
- **The program installed.** The operator installs it once in **Settings, Personal, Runtimes** (the tab is for the operator only; it shows `Not installed`, `Installed VERSION` or an update, with **Install**, **Update to VERSION** and **Back to previous version**). It installs the version the operator pinned with `OPENARTIFACT_EXTERNAL_CLAUDE_CODE_VERSION` or `OPENARTIFACT_EXTERNAL_OPENCODE_VERSION`; there is no "latest". The same is possible on the command line of the operator with `openartifact external install`.
- **Memory.** An agent job gets at least 2048 MiB; with the runner's default of four jobs at the same time, plan the memory of the host for them.

## What does not work

- **Tool nodes.** A coding agent has its own tools. An agent with an external runtime that has a tool node connected to its **Tools** port fails; remove the nodes or use the internal runtime.
- The **answer format**, the **provider**, the limits and the tools of OpenArtifact.
- The **subscription** of Claude.ai as a sign-in: only API keys.
- A **filter on the network.** A job with network access and an own connection holds the model key in the environment of the program, and the program can read it and reach the internet. With a provider that OpenArtifact keeps, the job holds only the token of its run and the key stays in the application ([External agents through your own gateway](agents-external-gateway.md#what-the-relay-is-and-what-a-step-shows)), but the program can still send out what it reads in the repository. Use external agents on repositories you trust: the repository and the text of the card can steer them. What the operator can do about the network is the subject of the operator's guide.

## Messages

The reason of the step when the agent cannot run (the runtime is not asked):

```text expected=external-no-runner
External agents run in a job of the runner: this instance runs without one (OPENARTIFACT_CODE_RUNTIME=unsandboxed), so Claude Code and OpenCode cannot run here
```

An agent with a tool node:

```text expected=external-tools
The runtime Claude Code cannot use tool nodes: remove the nodes connected to the Tools port or use the internal runtime
```

The program is not installed:

```text expected=external-not-installed
Claude Code is not installed yet. Install it in Settings, Personal (Runtimes)
```

| What you see | Why | Cure |
|--------------|-----|------|
| `max_iterations is a setting of the internal runtime and does not apply to Claude Code: leave it empty` | A setting of the other runtime is set (when you save). | Clear it. |
| `The provider openai is not available for Claude Code (one of anthropic, anthropic-bearer)` | The provider is not one of the runtime. | Choose a provider of the list. |
| `A run that pushes needs a repository: set the repository or switch pushing off` | **Push the new branch** is on and there is no repository (when you publish). | Set it or switch pushing off. |
| `A run that pushes needs a git credential (git_secret): choose it or switch pushing off` | A repository and a push, but no credential. | Choose the credential. |
| `Name the secret that holds the model key` | No model key. | Choose the secret (only a free OpenCode model needs none). |
| `The repository REPOSITORY resolved to an empty text: the card has no value for it` | The card field the repository comes from is empty. | Fill the field of the card. |
| `No git token for this address: the token is only used for HOST` | The repository is on another host than the credential's. The token is not sent there, and a private repository cannot be cloned. | Use a credential of that host. |

## Related

[Agent runtimes](agent-tools-runtime.md) · [Agents and prompts](agents-and-prompts.md), section "External coding agents, in short" · [GitHub](node-github.md) · [Agent tools](agent-tools.md)
