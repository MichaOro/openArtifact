---
id: security-running
title: Protection while running
summary: What the sandbox of Execute Command, the Code node and coding agents isolates (container, limits, network), which settings are the operator's, how the guard of outgoing requests and the write switches of tools fit in, and where the security events are recorded and read.
order: 2160
since: 0.1.0
tags: [sandbox, runner, container, limits, network, egress, guard, write switch, security events, audit log, operator]
---

# Protection while running

A pipeline can run commands, call addresses and let an agent decide what to do. Four protections stand between a run and the machine: the **sandbox** for code, the **guard** for outgoing requests, the **switches** of nodes that write, and the **security events** that record what happened.

## The sandbox

Three kinds of work run as code of someone else: the **Execute Command** node and its tool (shell or Python, [Execute Command](node-code.md)), the **Code** node (Python only, [The Code node](code-node.md)) and **external coding agents** ([Claude Code and OpenCode](agent-tools-runtime-external.md)). By default each **job** runs in a container of its own, started by a separate small service, the **runner**. The application sends the job to the runner over a socket; the runner builds the container from fixed options and removes it when the job ends or the run is stopped.

What the container has:

| Protection | Value |
|------------|-------|
| Own container per job | Nothing stays between two jobs, except a workspace the operator named ([Execute Command](node-code.md)). |
| Root file system | Read-only. The job writes to `/job` (a memory file system of 256 MiB by default) and `/tmp` (no executable files). |
| User and rights | An unprivileged user; every Linux capability dropped; `no-new-privileges`; not privileged. |
| Memory | 512 MiB by default, no swap beyond it. |
| Processes, open files, file size, CPU | 64 processes, 256 open files, 64 MiB per file, 1 CPU by default; no core dump; a CPU time limit just above the timeout. |
| Time | The **Timeout (seconds)** of the node, at most 600 (Execute Command) and below an operator ceiling. |
| Network | None, unless the node asks, the operator allows it and the runner offers a network (below). |
| Log | The container keeps no log; the output goes to the runner only and is cut at the output limit. |
| Application data | The database, the secret key and the token of the application are not in the container. Only the secrets the node names are given to the job, through its standard input. |

A **Code** node is stricter: Python only, never a network, never a workspace, never a secret, a few processes, and a `/job` where nothing can be executed. The message `A Code node takes no secrets` appears if one is named.

There is **no fallback**: if the runner is not reachable the node fails with `The sandbox runner is not reachable: Execute Command and the Code node need it (see the security guide)` and the code is never run inside the application.

### What the operator decides

These are settings of the instance. A pipeline author cannot change them.

| Setting | Default | Effect |
|---------|---------|--------|
| `OPENARTIFACT_CODE_NODES_ENABLED` | off | Execute Command and its tool do not run until it is `true`. The Code node has its own switch `OPENARTIFACT_CODE_SCRIPTS_ENABLED` (on). |
| `OPENARTIFACT_CODE_NODES_WITHOUT_TOKEN` | off | Whether Execute Command may run in an open instance. |
| `OPENARTIFACT_CODE_RUNTIME` | `sandbox` | `unsandboxed` runs commands as a child of the application with its rights; for development only, the start warns, and the Code node then does not run. |
| `OPENARTIFACT_CODE_RUNNER_SOCKET` | `/run/openartifact-runner/runner.sock` | Where the runner is. |
| `OPENARTIFACT_CODE_MEMORY_LIMIT_MB`, `..._PROCESS_LIMIT`, `..._FILE_SIZE_LIMIT_MB`, `..._OPEN_FILES_LIMIT`, `..._CPU_LIMIT`, `..._OUTPUT_LIMIT_BYTES` | 512, 64, 64, 256, 1.0, 65536 | The limits of every job. A node may ask for less output, never for more. |
| `OPENARTIFACT_CODE_NETWORK_ALLOWED` | off | Whether a node may ask for **Network access**. Without it: `This node asks for network access, which the instance does not allow (OPENARTIFACT_CODE_NETWORK_ALLOWED)`. The runner must also offer a Docker network (`OPENARTIFACT_RUNNER_NETWORK`). |
| `OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED` | off | The same for external coding agents, a switch of its own (and `OPENARTIFACT_RUNNER_AGENT_NETWORK` on the runner). |

On the runner (`OPENARTIFACT_RUNNER_*`) the operator also sets ceilings that cap whatever the application asks for (memory, processes, CPUs, time), the list of named workspaces (a node names a workspace, never a path) and, for agents, a network of its own with an optional egress proxy. A node can only **ask**; the policy of the application and then the ceilings of the runner decide what it gets.

Secrets given to a job are masked in its output ([Secrets in references](security-secret-references.md)). The secrets of a command are environment variables the code can read and send out: do not give a command a secret it should not hold.

## Outgoing requests

The HTTP request, GitHub and Postgres nodes, the tests of credentials and the tools of agents go through the **guard of outgoing requests**: no address of the cloud metadata services, no private address unless the operator allows it, no redirect, a size limit ([The guard of outgoing requests](integration-nodes-outgoing-guard.md)). The switches are `OPENARTIFACT_HTTP_ALLOW_PRIVATE_NETWORKS` for the nodes and `OPENARTIFACT_LLM_ALLOW_PRIVATE_NETWORKS` for the agent tools that call an address (MCP Client, Postgres Tool).

## Switches of nodes that write

A node or tool that changes something has a switch you turn on yourself: **Allow changes** on Postgres, the **Allow ...** switches of the GitHub node, **Allow writes** and **Read only** on tools ([Reading and writing tools](agent-tools-writes.md)). With the switch off the node cannot write, whatever an agent decides. A dry run skips nodes that write ([Dry run and observe mode](pipelines-dry-run.md)). What a token may do at the other system is the other system's decision: give a node a credential that may do only what the pipeline needs.

## The security events

The application keeps a record of what is security-relevant: who did what, when, and how it ended. Every event is written twice, to the database and as one JSON line on the log `openartifact.security` (the output of the container). The log line is the copy to trust after an incident, because the database belongs to the application.

What is recorded:

- sign-ins by token and by SSO, failed sign-ins, sign-outs, refused tokens and sessions, ended sessions,
- every change of a credential, a secret, an LLM provider, the run limits, the retention, the cleaning of storage and the emergency stop,
- every run of code: the runtime, the language, the network, the workspace, **how many** secrets, how it ended.
- every request of a coding agent that the **relay** turned away (`relay.refused`: the reason, the provider and the interface, never the token), at most once a minute for a run ([the relay](agents-external-gateway.md#what-the-relay-is-and-what-a-step-shows)).

Never recorded: a value, a token, a hash or the code. The detail holds names, counts and truth values, each text cut short. A refusal of an unknown visitor is stored at most 30 times a minute (the log line every time), so a flood of wrong tokens does not fill the disk. Events are kept 365 days (`OPENARTIFACT_SECURITY_EVENTS_KEEP_DAYS`, 1 to 3650).

There is no page for the events. The operator reads them with the access token:

| Request | Answer |
|---------|--------|
| `GET /api/security-events?limit=100` | The newest events first: `at`, `actor`, `action`, `target`, `outcome` (`ok`, `refused` or `failed`) and `detail`. `before=<at of the last one shown>` pages back; `limit` is 1 to 500. |
| `GET /api/security-events/refusals` | How many sign-ins were turned away since the application started, by kind, and when the last one was. Held in memory: a restart starts at zero. |
| `GET /api/credentials/NAME/events` | The history of one credential: created, updated, rotated, revoked, switched on or off, tested, deleted, and who did it. |

The `actor` is `admin` (the access token), `session` or `session:<subject>` (a signed-in browser), `token:<name>` (a token you made) or `open`.

## Typical mistakes

| What you see | Why | Cure |
|--------------|-----|------|
| `Execute Command nodes are switched off on this instance: set OPENARTIFACT_CODE_NODES_ENABLED=true in the environment and restart to switch them on` | The operator has not allowed commands. | Ask the operator, or use the Code node. |
| `Execute Command nodes need OPENARTIFACT_API_TOKEN: the application is open without it` | Commands do not run in an open instance. | Set an access token. |
| `The sandbox runner is not reachable: ...` | The runner is not running or the socket is wrong. | The operator starts the runner or fixes the socket. |
| `The language 'ruby' cannot run here` | A language other than `sh` or `python`. | Use one of them. |
| `The timeout must be 1 to 600 seconds` | The timeout of the node is out of range. | Set it between 1 and 600. |

## What OpenArtifact does not do

- It does not run commands inside the application when the sandbox is on and fails.
- It does not stop a node that may read a secret from sending it where the guard allows; it masks, it does not control meaning.
- It has no page for the security events and no alert: reading them, or collecting the log line, is the operator's job.

## Related pages

[The guard of outgoing requests](integration-nodes-outgoing-guard.md), [Reading and writing tools](agent-tools-writes.md), [Sign-in and access](security-access.md), [How credentials are stored](security-storage.md).
