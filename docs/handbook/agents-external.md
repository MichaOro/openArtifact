---
id: agents-external
title: External coding agents
summary: Run Claude Code or OpenCode as the agent, in a throw-away runner job that clones a repository, works on a new or a named branch and may push it; what it needs, what differs from the internal agent, what a run leaves, and how far this goes.
order: 1160
since: 0.1.0
tags: [agent, external, claude code, opencode, runner, repository, branch, runtime]
---

# External coding agents

An agent can use another **runtime**. The default, **OpenArtifact (internal)**, asks a model of a provider and runs the tool loop itself. The other two, **Claude Code** and **OpenCode**, are coding-agent programs (command-line tools). They read and change the files of a **repository**, which a question-and-answer agent cannot do. This page says what they are in OpenArtifact, what they need, and where it stops. The runtime of an agent and these external runtimes exist since 0.2.0.

## What it is, and what it is not

- A run starts a **job of the runner**: a container made for that run, never on the host. The job clones the repository, lets the program work on a **new branch** (named `openartifact/run-...`) or on a branch you name, and may push that branch. The base branch is never changed.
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
| **Provider** | Claude Code: `anthropic` or `anthropic-bearer`. OpenCode: `opencode` (free models, no key), `openrouter`, `anthropic`, `openai` or `openai-compatible`. The last of each is for [your own gateway](agents-external-gateway.md). Both may use a [provider you keep](agents-external-gateway.md#opencode-through-a-provider-you-keep) instead. |
| **Model** | Free text with suggestions. For OpenCode `provider/name`, for Claude Code a name or an alias such as `sonnet`. |
| **Secret of the model key** | The **name** of a stored secret, never the key. Empty only for a free OpenCode model. |
| **Model server (gateway)** | Optional: the address of a model server instead of the provider's own; `anthropic-bearer` and `openai-compatible` need it. A plain address without credentials. |
| **Repository** | `owner/repository` (`MichaOro/openArtifact`) or a full `https` address: fixed, `${card.NAME}`, `${input.NAME}` (from the run) or none. |
| **Base branch** | The branch the run starts from (`main` when empty); the run works on a new branch. Card field or run. |
| **Branch** | The name of the branch the run works on (`branch`), fixed, card field or run. Empty: the run makes a new branch of its own (`openartifact/run-...`). A branch that exists is continued ([Name the branch](#name-the-branch)). |
| **If the branch does not exist** | `branch_missing`, shown with a Branch: **Create it from the base branch** (default) or **Fail the step**. |
| **Target** | `target`, fixed, card field or run: the branch the work goes back to, fetched with its history and never pushed to ([The target of a branch](agents-external-target.md)). |
| **Bring in the target first** | `bring_in`, shown with a Target: the run merges the target into the branch before the program starts, and a conflict is left for the program ([Bring the target in](agents-external-target.md#bring-the-target-in)). Needs a Branch and Push. |
| **GitHub credential for git** | A credential of the type GitHub access token. Empty: no token, a public repository, read only. |
| **Push the new branch** | Default yes; needs a repository and a token. |
| **Max turns** | 1 to 200; empty: no limit. Claude Code only. |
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
temperature is a setting of the internal runtime and does not apply to Claude Code: leave it empty
```

```text expected=err-internal-external-setting
max_turns is a setting of the external runtimes: leave it empty with the runtime internal
```

A tool node on the **Tools** port of an external agent fails the node:

```text expected=err-external-tools
The runtime Claude Code cannot use tool nodes: remove the nodes connected to the Tools port or use the internal runtime
```

## The repository can come from the card

**Repository**, **Base branch**, **Branch** and **Target** each take one of four sources: **none**, **a fixed value**, **from a card field** (a field you define under the artifact fields) or **from the run** (an input the pipeline maps from an earlier step, such as a branch it created; in the node too). An empty or invalid value fails the step. The card dialog lists the fields a pipeline needs (**Needed fields**), and **Start processing** is greyed with `The card has no value for repository` while a required one is empty. The node uses the field's value at its start; a later edit reaches the next node, not the one that runs. The git token is sent only to the host of its credential (the credential's GitHub server): a repository on another host is cloned without it, and a private one fails with `No git token for this address: the token is only used for HOST`.

## Name the branch

By default a run makes a branch of its own, `openartifact/run-` and a short id. With **Branch** set, the run works on **that** branch: a name you choose, for example `export-csv`, that a pull request can use. With the setting empty, or a card field that is empty, the run makes its own name.

**If the branch does not exist** decides what happens when the name is free in the repository. **Create it from the base branch** (the default) makes the branch from the base branch and pushes it: use it for the first step. **Fail the step** stops the step before anything is cloned: use it for every later step, so that a mistyped name does not make a new branch. With **Fail the step** the Branch is needed: a card field that is empty, or no Branch at all, stops the step too, and **Start processing** asks for the field.

A branch that **exists** is **continued**, whichever you chose. The job clones that branch, the program works on top of it and the job pushes the new commit. The push can only **add** to what the run started from; nothing is forced. It never goes to the base branch or to the default branch of the repository. Before it clones, the job asks the repository, and a run that does not push works on the branch the same way and leaves nothing.

**A run leaves only what it pushes at its end.** The container is thrown away with the run, and everything in it that was not pushed is gone: files that were not committed, a commit that was not pushed, the state of the working copy. A later step, in the same pipeline or in an action you start a week later, sees only the pushed state of the branch on the remote. A step that fails before its push loses its work with the job.

The step says where it started: `started_from` is the commit the run started from, and `created` is false when it continued a branch. The next step starts from the `head` of this one, if nobody pushed in between.

**One run at a time.** While a step pushes to a branch, a second step of this application that pushes to it is refused when it starts and does not wait; start it again when the first has ended:

```text expected=err-branch-held
The branch export-csv is being worked on by the step Code, started 4 min ago: a branch has one run that pushes to it at a time. Start this step again when that run has ended
```

A person or another instance that pushes to the branch is not seen by this check; the push itself catches it, as below.

A fixed name that is not a branch name is refused when you save the draft and when you publish:

```text expected=err-branch-name
The branch is a branch name such as export-csv: it starts with a letter or digit, has only letters, digits, dots, underscores, slashes and dashes (at most 101 characters), has no .. and does not end in .lock or /
```

A name that comes from a card field is checked when the step starts, and the step fails before anything is cloned:

```text expected=err-branch-name-run
The branch a b is not a branch name such as export-csv: it starts with a letter or digit, has only letters, digits, dots, underscores, slashes and dashes (at most 101 characters), has no .. and does not end in .lock or /
```

The base branch is no name for the run's branch, whether it is fixed (when you save) or from a card field (when the step starts):

```text expected=err-branch-base
The branch main is the base branch: a run never pushes to it, so choose another name for its branch
```

The default branch of the repository is refused by the job, before the clone:

```text expected=err-branch-default
The branch main is the default branch of the repository: a run never pushes to it
```

With **Fail the step**, a name that is not in the repository stops the job before the clone:

```text expected=err-branch-missing
The branch export-csv does not exist in the repository, and the step is set to fail when it does not
```

With **Fail the step**, a card field that is empty, or no Branch, stops the step before any job:

```text expected=err-branch-fail-empty
The branch ${card.slug} resolved to an empty text: the card has no value for it, and the step fails when the branch does not exist
```

```text expected=err-branch-fail-unset
The step fails when the branch does not exist, and no Branch is set: set the Branch
```

When the branch changed while the agent worked, or the program rewrote its history, nothing is pushed and the step fails with the reason; the remote branch stays as it is:

```text expected=err-branch-changed
The branch export-csv changed in the repository while the agent worked (a push or a deletion): nothing was pushed, so that nothing is overwritten
```

```text expected=err-branch-appeared
The branch export-csv was created in the repository while the agent worked: nothing was pushed, so that nothing is overwritten
```

```text expected=err-branch-rewritten
The agent changed the history of the branch export-csv (a reset, a rebase or an amend of earlier commits): nothing was pushed, so that no earlier commit is lost
```

## What a run leaves

The step records the runtime, the version of the program that ran, the git result and the usage, as data:

```json expected-data=external-data-keys step=Ask
["agent_id", "agent_version", "cli_version", "git", "model", "runtime", "usage"]
```

- `git`: `branch`, `base`, `started_from` (the commit the run started from), `commit`, `pushed`, `created` (the run made the branch on the remote), `head` (the commit it pushed), `target`, `target_head`, `target_contained`, `ahead`, `behind`, `merged`, `conflicts` ([the target](agents-external-target.md)), `changed_files` and a `reason` when nothing was pushed.
- `usage`: the number of `turns`, a `cost_usd` when the program reports one, and its token counts.
- The answer of the program is the output. The prompts are **not** kept as files (`user_prompt.md` and `system_prompt.md` exist only for the internal agent).

A **dry run** does not clone, push or spend tokens; the step says what it would have done:

```text expected=dry-external
Dry run: would have run Claude Code on the repository https://github.com/acme/site and push a new branch
```

With a **Branch**, it names the branch and says what happens when it is missing (a reference such as `${card.NAME}` is shown as it is written):

```text expected=dry-external-branch
Dry run: would have run Claude Code on the repository https://github.com/acme/site and push the branch export-csv (created from the base branch when it is missing)
```

```text expected=dry-external-branch-fail
Dry run: would have run Claude Code on the repository https://github.com/acme/site and push the branch export-csv (the step fails when it is missing)
```

## Your own gateway (LiteLLM)

A gateway of your own serves both programs with your keys: OpenCode through the provider `openai-compatible`, Claude Code through `anthropic` or `anthropic-bearer`. [External agents through your own gateway](agents-external-gateway.md) has the details. An OpenCode agent:

```json expected=gateway-opencode-settings
{"runtime": "opencode", "ext_provider": "openai-compatible", "ext_gateway": "http://litellm:4000/v1", "model": "ai-hub/deepseek-v4-flash-sovereign", "ext_secret": "LITELLM_KEY", "push": false}
```

## How far it goes

- Implemented: both programs, the settings above, the repository and the branch, the push, the install, the dry run and the result data.
- Not there: tool nodes and the answer format for these agents, a subscription as the key, and a network filter for the job inside OpenArtifact (an operator can put the jobs behind an egress proxy, see the deployment documentation).

## Limits

- At most 3600 seconds for the run, at most 200 turns if you set a limit (Claude Code).
- A branch you name is neither the base branch nor the default branch and has at most 101 characters. A run only adds commits. Only steps of this application are kept apart: one run pushes to a branch at a time.

## Related pages

- [The agents page and the agent editor](agents-definitions.md) and [The Agent node](node-agent.md).
- [Agents and prompts](agents-and-prompts.md), section "External coding agents, in short".
