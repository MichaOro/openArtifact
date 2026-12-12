---
id: node-code
title: Execute Command
summary: Run a shell script or Python program in a container of its own, the result line that sets values and variables, when the node is allowed to run and what it says when it is not.
order: 820
since: 0.1.0
tags: [execute command, code, sh, python, shell, runner, sandbox, secrets, network]
---

# Execute Command

The **Execute Command** node (group Core, stored as the kind `code`) runs shell commands or a Python program. It can start programs and, when you allow it, reach a network and a directory of the machine, which the [Code node](node-script.md) cannot. Because of that power it is **off until the operator of the instance switches it on**.

## When to use it

- Use it when you need a command: `grep`, `sort`, `git`-like tools that the image holds, a shell pipeline, a Python program that imports what the [Code node](node-script.md) may not.
- Use the **Code** node instead when plain Python is enough: it needs no consent of the operator, runs without network and secrets, returns files and data in a defined shape ([The Code node](code-node.md)).
- Use an HTTP request node, not `curl` in a command, to call a web service.

## Settings, ports and result

<!-- node-reference: code -->
Found in the + menu under Core.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Language | `language` | choice: `sh`, `python` | sh | Core | — |
| Code | `code` | code, up to the [content length](references-limits.md) | empty | Core | Runs in a container of its own, without the application's data or network; stored as it is (no secrets, no ${...}). context.json is the run; a last line {"ok": true, "vars": {...}} sets variables. |
| Secrets | `secrets` | text, several lines, up to 2000 characters | empty | Advanced | One secret name per line; each is an environment variable of that name, like $API_KEY. A missing secret fails the node. |
| Sets variables | `sets_variables` | text, several lines, up to 2000 characters | empty | Advanced | Optional: the variables this code sets, one per line, as in "vars". They feed the suggestions; a difference is noted in the step and does not fail the node. |
| Network access | `network` | on or off | off | Advanced | Off: the code has no network interface at all. On: it joins the network the operator gives jobs; the instance must allow it (OPENARTIFACT_CODE_NETWORK_ALLOWED), else the node fails. |
| Workspace | `workspace` | text, up to 32 characters | empty | Advanced | Optional: the name of a directory the operator gave the runner (OPENARTIFACT_RUNNER_WORKSPACES); it is /workspace in the job. A name, never a path. |
| Workspace access | `workspace_access` | choice: Read only (`read`), Read and write (`write`) | Read only | Advanced | Write is refused when the operator gave the workspace read only. |
| Timeout (seconds) | `timeout_seconds` | whole number, 1 to 600 | 30 | Optional | — |
| Output limit | `output_limit_bytes` | size in bytes, 1024 to 67108864 | none | Optional | The most this node keeps of its output and its errors, each; the rest is cut off. Never above the limit of the instance (64 KiB unless changed). |
| Read only | `read_only` | on or off | off | Optional | Tick it when this code only reads and changes nothing. A dry run then runs it; otherwise it skips it as a change. |
| If the node fails | `on_failure` | choice: Stop the run (`fail`), Continue (`continue`), Error output (`error_output`) | Stop the run | Optional | Stop the run ends the action as failed; Continue goes on through On Pass and keeps the error as data. Error output goes on through On Fail, which shows only then. |
| Retry on fail | `retry` | retry rule | none | Optional | Tries this node again when it fails; the run does not start over. A write that is tried again (HTTP, Postgres, GitHub) can happen twice. |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.

**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Input | Input | `in` | always |
| Output | On Pass | `pass` | always |
| Output | On Fail | `fail` | only when If the node fails is Error output (`error_output`) |

**Result**

- The node leaves an output and data that later nodes can refer to.
- It sets run variables from the setting Sets variables.
- If the node fails, its result carries a `reason` (text) and an `error_kind` (a short keyword from one list that all nodes share); the setting If the node fails decides whether the run stops or goes on.
<!-- /node-reference -->

## When it is allowed

A node of this kind runs only when all of the following hold. They are settings of the instance, not of the pipeline, and the operator sets them in the environment of the application.

| Condition | What the code does when it is not met | Message of the step | Kind |
|-----------|---------------------------------------|---------------------|------|
| `OPENARTIFACT_CODE_NODES_ENABLED=true`. The default is off. | The node does not run. The editor marks the kind **Switched off** in the plus menu. | `Execute Command nodes are switched off on this instance: set OPENARTIFACT_CODE_NODES_ENABLED=true in the environment and restart to switch them on` | `permission_denied` |
| An access token is set (`OPENARTIFACT_API_TOKEN`), or `OPENARTIFACT_CODE_NODES_WITHOUT_TOKEN=true` is set as well. An instance without a token is open to everyone who reaches its address, so everyone could run commands. | The node does not run. | `Execute Command nodes need OPENARTIFACT_API_TOKEN: the application is open without it` | `permission_denied` |
| A runner is reachable. The default runtime, `OPENARTIFACT_CODE_RUNTIME=sandbox`, sends every job to the runner service, which starts a container for it. | The node fails; it never runs the command inside the application. | `The sandbox runner is not reachable: Execute Command and the Code node need it (see the security guide)` | `unavailable` |
| For **Network access**: `OPENARTIFACT_CODE_NETWORK_ALLOWED=true` (and a network that the runner offers). | The node fails. | `This node asks for network access, which the instance does not allow (OPENARTIFACT_CODE_NETWORK_ALLOWED)` | `permission_denied` |

The first two are checked in this order before anything else. `OPENARTIFACT_CODE_RUNTIME=unsandboxed` runs the command as a child process of the application itself, with the rights of the application over its data and network; the application logs a warning, and it is meant for development only. With it, a node that asks for **Network access** or a **Workspace** is refused.

## What the code sees

The command runs in a working directory of its own with a file `context.json`: the run as JSON (`card`, `vars`, `nodes`), read only. Its environment holds only `PATH`, `LANG`, `HOME` and the **Secrets** the node lists, each as a variable of its name (`$API_KEY`); the token and keys of the application are never in it. A secret that is missing fails the node, and a secret value in the output is replaced by `***`. A reference such as `${card.title}` is not replaced inside the code: read `context.json` instead.

## The result line

The exit code decides: `0` passes, any other code fails with `Exit code N`. Output is what the command printed to standard output, followed by `[stderr]` and what it printed to standard error. The code can say more with a **last non-empty line of standard output** that is one JSON object with a boolean `ok`:

| Key | Meaning |
|-----|---------|
| `ok` | `false` fails the node even with exit code 0, with the kind `script_failed`. |
| `reason` | The reason of a failure (text). |
| `data` | An object of values for later nodes, at most 1048576 characters (1 Mi) as JSON; a longer one fails the node (`The result of the code does not fit: ...`). The line itself is read up to 4 MiB. |
| `vars` | Variables for the run, read as `${var.name}` ([Variables and references](variables-and-references.md)). **Sets variables** lists their names so that the editor can suggest them. |

## Step by step

1. Add **Execute Command** from the group Core. Without consent of the operator the menu shows it as switched off.
2. Choose the **Language**, `sh` or `python`, and write the **Code**.
3. List the secrets the command needs under **Secrets**, one name per line (they must exist in the credential store).
4. Set the **Timeout (seconds)**: 1 to 600, 30 by default. At the limit the command and everything it started is ended.
5. Connect **On Pass**, and choose **If the node fails** for the failing case ([When a node or an action fails](actions-failures.md)).

## Example: a command with a result line

**Run** prints a line and then the result line, which sets the variable `count`. **Note** reads it.

```text example=cmd-run
Trigger.out -> Run.in
Run.pass -> Note.in
Note.pass -> Output.pass
```

```text setting=cmd-run.Run.code
echo "counting"
echo '{"ok": true, "data": {"n": 3}, "vars": {"count": 3}}'
```

```text setting=cmd-run.Note.fields
seen = ${var.count}
```

The step **Run** shows both lines as its output:

```text expected=cmd-run step=Run
counting
{"ok": true, "data": {"n": 3}, "vars": {"count": 3}}
```

The step **Note** read the variable:

```text expected=cmd-run step=Note
{"seen":"3"}
```

## Typical mistakes

| What you see | Why | Cure |
|--------------|-----|------|
| `Exit code 3` | The command ended with a code other than 0. | Read the output of the step; end with `exit 0` when a non-zero code is not an error. |
| `nope` (your own reason) | The result line said `"ok": false` with the reason `nope`. | The command decided to fail; fix what it checks. |
| `Timeout after 1 s` | The command ran longer than **Timeout (seconds)**. | Raise the timeout (up to 600) or make the command faster. |
| `The code is empty` | **Code** is empty. | Write the command. |
| `Secret API_KEY does not exist` | **Secrets** names a secret that is not in the store. | Create the secret or remove the line. |
| The messages of the table above | The instance does not allow the node. | Ask the operator, or use the Code node. |

## Limits

Code up to the content length (100000 characters by default); the output of the node is cut at **Output limit** (never above 64 KiB unless the operator changed it) and ends with `[output truncated]`; the container has limits for memory (512 MiB by default), processes, file size and CPU that the operator sets. **Retry on fail** tries the command again: do not retry a command that writes.

Related pages: [Code](node-script.md), [The Code node](code-node.md), [Failures and their kinds](execution-nodes-failures.md), [When a node or an action fails](actions-failures.md).
