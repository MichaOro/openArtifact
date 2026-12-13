---
id: agents-external
title: External coding agents
summary: Run Claude Code or OpenCode as the agent, in a throw-away runner job that clones a repository, works on a new branch and may push it; what it needs, what differs from the internal agent, what a run leaves, and how far this goes.
order: 1160
since: 0.1.0
tags: [agent, external, claude code, opencode, runner, repository, branch, runtime]
---

# External coding agents

An agent can use another **runtime**. The default, **OpenArtifact (internal)**, asks a model of a provider and runs the tool loop itself. The other two, **Claude Code** and **OpenCode**, are coding-agent programs (command-line tools). They read and change the files of a **repository**, which a question-and-answer agent cannot do. This page says what they are in OpenArtifact, what they need, and where it stops. The runtime of an agent and these external runtimes exist since 0.2.0.

## What it is, and what it is not

- A run starts a **job of the runner**: a container that exists for that run and never runs on the host. The job clones the repository, lets the program work on a **new branch** (named `openartifact/run-...`, or the name you give it), and may push that branch. The base branch is never changed.
- The program has its **own tools**. Tool nodes, the answer format, the provider list of OpenArtifact and the limits of the loop do not apply. A setting of the other runtime is refused when you save, not ignored.
- The prompt is filled in the same way as for the internal agent: `${input.NAME}` and `${card.NAME}` work, and the same rule holds, an agent sees only its prompt. The program has no board tools.
- Commenting or opening a pull request is the work of a **GitHub node** after the agent; the agent itself has no GitHub API.
- **It is not a sandbox for the network.** The job can reach the internet, and the repository it reads and the text of the card in its prompt can steer it. Use external agents on repositories you trust. **Bare mode** (default on) keeps the hooks, servers and plugins of the repository from running.

## What it needs

1. A **runner**. An instance that runs without one (`OPENARTIFACT_CODE_RUNTIME=unsandboxed`) cannot run external agents:

```text expected=err-no-runner
External agents run in a job of the runner: this instance runs without one (OPENARTIFACT_CODE_RUNTIME=unsandboxed), so Claude Code and OpenCode cannot run here
```

2. The program installed. The editor says `Claude Code is not installed yet.` with the link **Install it in Settings → Personal → Runtimes**; the installation (the version the operator pinned) is done there by the operator, and needs the runner.
3. A **model key** as a stored secret (only the name goes into the agent), except for a free OpenCode model.
4. For a run that **pushes**: a repository and a GitHub token.

Only API keys are accepted. A subscription of a person is not a way to run the programs.

## Set it up

On the agent, switch on **Runtime & Limits** under **Options** and choose the **Runtime**. The settings of an external runtime:

| Setting | What it is |
|---|---|
| **Provider** | For Claude Code: `anthropic`. For OpenCode: `opencode` (free models, no key), `openrouter`, `anthropic` or `openai`. |
| **Model** | Free text with suggestions. For OpenCode `provider/name`, for Claude Code a name or an alias such as `sonnet`. |
| **Secret of the model key** | The **name** of a stored secret, never the key. Empty only for a free OpenCode model. |
| **Model server (gateway)** | Optional: the address of a model server instead of the provider's own. A plain address without credentials. |
| **Repository** | A plain `https` address, fixed, or from a card field (`${card.NAME}`), or none. |
| **Base branch** | The branch the run starts from (`main` when empty); the run works on a new branch. May come from a card field. |
| **Branch** | The name of the new branch (`branch`), fixed or from a card field. Empty: the run makes a name of its own (`openartifact/run-...`). The branch must not exist yet ([Name the branch](#name-the-branch)). |
| **GitHub credential for git** | A credential of the type GitHub access token. Empty: no token, a public repository, read only. |
| **Push the new branch** | Default yes. A run that pushes needs a repository and a token. |
| **Max turns** | 1 to 200, Claude Code only. OpenCode ends at the time limit. |
| **Time limit of the run** | 1 to 3600 seconds. |
| **Ignore the repository's own settings** | Bare mode, default yes. |

The Agent node can override the runtime and each of these settings ([The Agent node](node-agent.md)). **Publish** asks for what a run needs:

```text expected=err-external-incomplete
Choose the provider of the model
A run that pushes needs a repository: set the repository or switch pushing off
Name the secret that holds the model key
```

```text expected=err-external-git
A run that pushes needs a git credential (git_secret): choose it or switch pushing off
```

A setting that belongs to the other runtime is refused when you save the draft, with its name:

```text expected=err-external-internal-setting
provider_id is a setting of the internal runtime and does not apply to Claude Code: leave it empty
```

```text expected=err-internal-external-setting
max_turns is a setting of the external runtimes: leave it empty with the runtime internal
```

A tool node on the **Tools** port of an external agent fails the node:

```text expected=err-external-tools
The runtime Claude Code cannot use tool nodes: remove the nodes connected to the Tools port or use the internal runtime
```

## The repository can come from the card

**Repository**, **Base branch** and **Branch** can each be **none**, **a fixed value** or **from a card field**. The field is one you define yourself (under the artifact fields); then one agent works on the repository its card names. The card dialog lists the fields a pipeline needs (**Needed fields**), and **Start processing** is greyed with `The card has no value for repository` while a required one is empty. That check is made once, when the run starts; the node uses the value its field has when it starts, and a later edit of the field reaches the next node, not the one that runs. The git token is sent only to the host of its credential (the credential's GitHub server): a repository on another host is cloned without it, and a private one fails with `No git token for this address: the token is only used for HOST`.

## Name the branch

By default a run makes a branch of its own, `openartifact/run-` and a short id. With **Branch** set, the run creates **that** branch from the base branch and pushes it: a name you choose, for example `export-csv`, that a pull request can use. With the setting empty, or a card field that is empty, the run makes its own name as before.

The run only **creates** the branch. It never changes a branch that exists, and it never pushes to the base branch or to the default branch of the repository. Before it clones, the job asks the repository, and the step fails with the reason when the name is taken or is the default branch. If the branch appears while the agent works, the push is refused and the step fails in the same way. A run that does not push is not asked and needs no free name.

**A run leaves only what it pushes at its end.** The container is thrown away with the run, and everything in it that was not pushed is gone: files that were not committed, a commit that was not pushed, the state of the working copy. A later step, in the same pipeline or in an action you start a week later, sees only the pushed state of the branch on the remote. A step that fails before its push loses its work with the job.

A fixed name that is not a branch name is refused when you save the draft and when you publish:

```text expected=err-branch-name
The branch is a branch name such as export-csv: it starts with a letter or digit, has only letters, digits, dots, underscores, slashes and dashes (at most 101 characters), has no .. and does not end in .lock or /
```

A name that comes from a card field is checked when the step starts, and the step fails before anything is cloned:

```text expected=err-branch-name-run
The branch a b is not a branch name such as export-csv: it starts with a letter or digit, has only letters, digits, dots, underscores, slashes and dashes (at most 101 characters), has no .. and does not end in .lock or /
```

The base branch is no name for the new branch, whether it is fixed (when you save) or from a card field (when the step starts):

```text expected=err-branch-base
The branch main is the base branch: choose another name for the branch the run creates
```

The default branch of the repository is refused by the job, before the clone:

```text expected=err-branch-default
The branch main is the default branch of the repository: a run never pushes to it
```

A name that exists in the repository fails the step, whether the job finds it before the clone or the push is refused because it appeared meanwhile; nothing on the remote is changed:

```text expected=err-branch-exists
The branch export-csv already exists in the repository: the run creates its branch and does not change an existing one
```

## What a run leaves

The step records the runtime, the version of the program that ran, the git result and the usage, as data:

```json expected-data=external-data-keys step=Ask
["agent_id", "agent_version", "cli_version", "git", "model", "runtime", "usage"]
```

- `git`: `branch`, `base`, `commit`, `pushed`, `created` (the run made the branch on the remote), `head` (the commit it pushed), `changed_files` and a `reason` when nothing was pushed.
- `usage`: the number of `turns`, a `cost_usd` when the program reports one, and its token counts.
- The answer of the program is the output. The prompts are **not** kept as files (`user_prompt.md` and `system_prompt.md` exist only for the internal agent).

A **dry run** does not clone, push or spend tokens; the step says what it would have done:

```text expected=dry-external
Dry run: would have run Claude Code on the repository https://github.com/acme/site and push a new branch
```

With a **Branch**, it names the branch it would create (a reference such as `${card.NAME}` is shown as it is written):

```text expected=dry-external-branch
Dry run: would have run Claude Code on the repository https://github.com/acme/site and push the new branch export-csv
```

## How far it goes

- Implemented: both programs, the settings above, the repository from a card field, the branch (made by the run or named by you) and the push, the install by the operator, the dry run, and the result data.
- Not there: tool nodes and the answer format for these agents, a custom OpenAI-compatible provider for OpenCode, a subscription as the key, and a filter for the network of the job inside OpenArtifact (an operator can put the jobs behind an egress proxy, see the deployment documentation).
- A run needs a runner, which the operator sets up.

## Limits

- At most 3600 seconds for the run, at most 200 turns (Claude Code).
- The repository address is a plain `https` address; a base branch is a branch name such as `main`.
- A branch you name is **created, never continued**: the name must be free in the repository, and it is neither the base branch nor the default branch. A branch name has at most 101 characters.

## Related pages

- [The agents page and the agent editor](agents-definitions.md) and [The Agent node](node-agent.md).
- [Agents and prompts](agents-and-prompts.md), section "External coding agents, in short".
