---
id: operation-config-code
title: Settings for code, HTTP and coding agents
summary: The environment variables that decide whether Execute Command and Code nodes run, how much one job may use, the limits of files and HTTP answers, the settings of the runner and what a coding-agent job gets at least.
order: 2230
since: 0.1.0
tags: [configuration, environment, runner, sandbox, execute command, code node, limits, memory, processes, workspaces, network, coding agents]
---

# Settings for code, HTTP and coding agents

This page continues [The settings of the environment](operation-config.md). It lists the variables for everything that runs a program or calls another system: Execute Command and Code nodes, files of an execution, HTTP requests, coding agents, and the **runner**, the separate service that starts a container for every job ([Agent runtimes](agent-tools-runtime.md)). How the variables are read is explained on the first page.

Two sets of numbers meet here. The `OPENARTIFACT_CODE_*` settings say what **one job** asks for. The `OPENARTIFACT_RUNNER_*` settings are the **ceilings** of the runner: a job gets the smaller of the two, and for a coding agent at least the floor given below, unless the ceiling is lower.

## Execute Command and Code nodes

| Variable | Default | Allowed | Meaning |
|----------|---------|---------|---------|
| `OPENARTIFACT_CODE_NODES_ENABLED` | `false` | true or false | Whether Execute Command nodes and the Execute Command Tool run. Off: a node fails with a message that names this variable ([Execute Command](node-code.md)). |
| `OPENARTIFACT_CODE_SCRIPTS_ENABLED` | `true` | true or false | Whether Code nodes run. They run only in the sandbox ([Code](node-script.md)). |
| `OPENARTIFACT_CODE_NODES_WITHOUT_TOKEN` | `false` | true or false | Allows Execute Command nodes in open mode (no token). For local work on a trusted machine only. |
| `OPENARTIFACT_CODE_RUNTIME` | `sandbox` | one of sandbox, unsandboxed | Where jobs run. `sandbox`: in a container of their own through the runner; without a runner the node fails. `unsandboxed`: as a child of the application, for development only; the Code node and coding agents do not run then. |
| `OPENARTIFACT_CODE_RUNNER_SOCKET` | `/run/openartifact-runner/runner.sock` | a path | Where the application finds the runner's socket. |
| `OPENARTIFACT_CODE_NETWORK_ALLOWED` | `false` | true or false | Whether a node may ask for network access at all. The runner must offer a network too. |
| `OPENARTIFACT_CODE_MEMORY_LIMIT_MB` | `512` | 64 to 65536 | Memory of one job, in MiB, without swap. |
| `OPENARTIFACT_CODE_PROCESS_LIMIT` | `64` | 1 to 4096 | Processes and threads of one job. |
| `OPENARTIFACT_CODE_CPU_LIMIT` | `1` | more than 0 to 64 | CPUs of one job. |
| `OPENARTIFACT_CODE_FILE_SIZE_LIMIT_MB` | `64` | 1 to 10240 | The largest file one job may write, in MiB. |
| `OPENARTIFACT_CODE_OPEN_FILES_LIMIT` | `256` | 16 to 65536 | Open files of one job. |
| `OPENARTIFACT_CODE_OUTPUT_LIMIT_BYTES` | `65536` | 1024 to 6.71089e+07 | The longest standard output and standard error kept of a node, each, in bytes. A node may set a lower one. |

## Files of an execution

| Variable | Default | Allowed | Meaning |
|----------|---------|---------|---------|
| `OPENARTIFACT_RUN_FILES_MAX_COUNT` | `50` | 1 to 200 | Files in one result of a Code node ([Passing files between nodes](passing-data-files.md)). |
| `OPENARTIFACT_RUN_FILES_MAX_FILE_BYTES` | `1048576` | 1024 to 4.1943e+06 | Bytes of one file. |
| `OPENARTIFACT_RUN_FILES_MAX_NODE_BYTES` | `5242880` | 1024 to 1.67772e+07 | Bytes of all files of one node. |
| `OPENARTIFACT_RUN_FILES_MAX_EXECUTION_BYTES` | `52428800` | 1024 to 1.07374e+09 | Bytes of all files of one execution. |
| `OPENARTIFACT_SCRIPT_INPUT_MAX_BYTES` | `2097152` | 1024 to 2.09715e+06 | Bytes of the input files one Code node opens. |

## HTTP requests and tools

| Variable | Default | Allowed | Meaning |
|----------|---------|---------|---------|
| `OPENARTIFACT_HTTP_RESPONSE_LIMIT_BYTES` | `1048576` | 1024 to 1.07374e+09 | The longest response an HTTP node reads, in bytes. The rest is cut off. |
| `OPENARTIFACT_HTTP_ALLOW_PRIVATE_NETWORKS` | `false` | true or false | Whether HTTP nodes may call loopback and private addresses ([Outgoing requests and the guard](integration-nodes-outgoing-guard.md)). |
| `OPENARTIFACT_LLM_ALLOW_PRIVATE_NETWORKS` | `false` | true or false | Whether the tools of an agent (MCP Client, Postgres Tool) may use such addresses. A tool needs its own switch as well. |

## Coding agents

| Variable | Default | Allowed | Meaning |
|----------|---------|---------|---------|
| `OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED` | `false` | true or false | Whether the job of a coding agent, and the install job of its program, may ask for network access ([Claude Code and OpenCode](agent-tools-runtime-external.md)). |
| `OPENARTIFACT_EXTERNAL_AGENTS_PROTECTED_BRANCHES` | empty | text | Branch names, comma separated, that no node moves or deletes, for example `release, staging`. The default branch of a repository is always protected. The GitHub node reads it for its Branch writes ([GitHub, writing operations](node-github-write.md)). |
| `OPENARTIFACT_EXTERNAL_CLAUDE_CODE_VERSION` | `2.1.326` | a version, three numbers with dots | The fixed version of Claude Code that `openartifact external install claude-code` installs. |
| `OPENARTIFACT_EXTERNAL_OPENCODE_VERSION` | `1.19.6` | a version, three numbers with dots | The fixed version of OpenCode that `openartifact external install opencode` installs. |

## The runner

The runner is a service of the compose file. It does **not** read `deploy/.env`: the compose file hands it the variables below by name, and nothing else. A change to one of them is a change in `deploy/.env` and `docker compose -f deploy/docker-compose.yml up -d`. Without Docker you start the runner yourself with `python -m openartifact.runtime.runner` and these variables in its environment.

Passed on by the compose file (the compose default is the one in the table):

| Variable | Default | Allowed | Meaning |
|----------|---------|---------|---------|
| `OPENARTIFACT_RUNNER_SCOPE` | `openartifact` | text of lower-case letters, digits, `_`, `.` and `-` | The label of this runner's containers. A second installation on the same Docker host needs its own. |
| `OPENARTIFACT_RUNNER_MAX_PARALLEL` | `4` | 1 to 256 | Jobs at the same time. A further job waits for a place, until its own time limit. |
| `OPENARTIFACT_RUNNER_MEMORY_MAX_MB` | `2048` | 16 to 65536 | The most memory one job may get, in MiB. It wins over every limit a node asks for. |
| `OPENARTIFACT_RUNNER_AGENT_TIMEOUT_MAX_SECONDS` | `1800` | 1 to 3600 | The longest a coding-agent job may run, in seconds. |
| `OPENARTIFACT_RUNNER_NETWORK` | empty | a Docker network name | The Docker network a job joins when it asks for network and `OPENARTIFACT_CODE_NETWORK_ALLOWED` allows it. Empty: no job gets a network. |
| `OPENARTIFACT_RUNNER_WORKSPACES` | empty | text | The host folders a job may see under `/workspace`, as `NAME=/path:ro;NAME2=/path:rw:uid=1000`. Empty: none. |

Other settings of the runner have defaults and the compose file does not pass them. They are the ceilings a node cannot exceed. To change one, add it to the `environment:` list of the `runner` service in the compose file:

| Variable | Default | Allowed | Meaning |
|----------|---------|---------|---------|
| `OPENARTIFACT_RUNNER_PROCESSES_MAX` | `512` | 1 to 4096 | The most processes and threads of one job. |
| `OPENARTIFACT_RUNNER_CPUS_MAX` | `2` | more than 0 to 64 | The most CPUs of one job. |
| `OPENARTIFACT_RUNNER_TIMEOUT_MAX_SECONDS` | `600` | 1 to 3600 | The longest an Execute Command or Code job may run, in seconds. |
| `OPENARTIFACT_RUNNER_FILE_MAX_MB` | `1024` | 1 to 10240 | The largest file one job may write, in MiB. |
| `OPENARTIFACT_RUNNER_OPEN_FILES_MAX` | `4096` | 16 to 65536 | The most open files of one job. |
| `OPENARTIFACT_RUNNER_OUTPUT_MAX_BYTES` | `67108864` | 1024 to 6.71089e+07 | The most output one job returns, in bytes. |
| `OPENARTIFACT_RUNNER_JOB_DIRECTORY_MB` | `256` | 1 to 16384 | The size of the job's own `/job` and `/tmp`, in MiB. Both count against its memory. |

### What a job gets at least

A coding agent needs more than a short command. Its job gets **at least** the floor of its kind, even when `OPENARTIFACT_CODE_*` says less. The ceiling of the runner is stronger than a floor.

| Kind of job | Memory | Processes | Largest file | Open files | Output |
|-------------|--------|-----------|--------------|------------|--------|
| Coding agent | 2048 MiB | 256 | 256 MiB | 1024 | 1 MiB |
| Installing a coding-agent program | 512 MiB | no floor | 1024 MiB | no floor | 64 KiB |

### What the runner says

- At its start the runner checks the memory ceiling. If `OPENARTIFACT_RUNNER_MEMORY_MAX_MB` is below 2048 it logs a warning: `The memory ceiling OPENARTIFACT_RUNNER_MEMORY_MAX_MB=... is below the 2048 MiB that an agent job needs at least: such a job gets only the ceiling, whatever OPENARTIFACT_CODE_MEMORY_LIMIT_MB asks for, and may be stopped for its memory`.
- `The image ... is not on this Docker host: every job will fail` is logged when the image is missing.
- The application shows `Runner directory not reachable` in its window of start notes when the folder of the runner's socket is missing while Execute Command is switched on.
- With a proxy for coding agents and a network that is not internal, the runner logs that `OPENARTIFACT_RUNNER_AGENT_PROXY is set, but the network ... is not internal` and refuses agent jobs that ask for network.

Plan the memory of the **host**: the memory of the jobs is not part of the 1 GB of the application's container. At most `OPENARTIFACT_RUNNER_MAX_PARALLEL` jobs run at once, so reserve that number times the memory of one job (2048 MiB for a coding agent).

## Typical mistakes

| What you see | Cause and cure |
|--------------|----------------|
| An Execute Command node fails and names `OPENARTIFACT_CODE_NODES_ENABLED` | The node is off on purpose. Set it to `true` and start the application again ([Execute Command](node-code.md)). |
| A Code node or a coding agent fails because there is no runner | `OPENARTIFACT_CODE_RUNTIME` is `unsandboxed`, or the runner is not running. Check `docker compose -f deploy/docker-compose.yml ps`. |
| A job is stopped for its memory | The node asks for more than `OPENARTIFACT_CODE_MEMORY_LIMIT_MB`, or the ceiling `OPENARTIFACT_RUNNER_MEMORY_MAX_MB` is lower than the job needs. Raise both. |
| A node that asks for network gets none | Both switches are needed: `OPENARTIFACT_CODE_NETWORK_ALLOWED=true` for the application and a network in `OPENARTIFACT_RUNNER_NETWORK`. |
| A second installation on the same Docker host removes the jobs of the first | They share the scope. Give each its own `OPENARTIFACT_RUNNER_SCOPE`. |

## Limits

- A job never gets more than the ceilings of the runner, whatever a node or a setting asks for.
- The runner starts at most `OPENARTIFACT_RUNNER_MAX_PARALLEL` jobs at the same time.
- The runner uses the Docker socket. Whoever controls the runner controls the Docker host: do not give it to anyone you do not trust.

## Related pages

- [Operation and administration](operation.md)
- [Agent runtimes](agent-tools-runtime.md)
- [Claude Code and OpenCode](agent-tools-runtime-external.md)
- [Execute Command](node-code.md)
