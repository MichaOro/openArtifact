---
id: agent-tools-runtime
title: Agent runtimes
summary: Where an agent runs, the three runtimes (OpenArtifact itself, Claude Code, OpenCode), what each can do, where each tool runs, what the runner is and which switches of the operator the tools need.
order: 1207
since: 0.1.0
tags: [agent runtimes, runtime, internal, runner, sandbox, container, claude code, opencode, operator]
---

# Agent runtimes

An agent is a prompt, a model and tools. The **runtime** says **where** that agent runs and who carries out its work. OpenArtifact has three, fixed in the product:

| Runtime (the label of the editor) | Stored as | Where it runs | What it is for |
|-----------------------------------|-----------|---------------|----------------|
| **OpenArtifact (internal)** | `internal` | In OpenArtifact itself. It asks a model of a provider and runs the loop of tool calls. | Questions answered in text: read, summarise, judge, decide, fill a document. This is the default and the only runtime that uses tool nodes. |
| **Claude Code** | `claude_code` | As a coding-agent program in a job of the runner, in a container that exists for that run. | Work on the files of a repository. |
| **OpenCode** | `opencode` | The same, with another coding-agent program. | The same; can use a free model without a key. |

The runtime is a setting of the agent, in the section **Runtime** of the tab **Runtime & Limits** of the agent editor; the node that uses the agent may override it, like any other setting of the agent. A setting that does not belong to the chosen runtime is refused when you save, never silently ignored. This page is about the first runtime and the runner that several parts of this chapter need; the coding agents are on [Claude Code and OpenCode](agent-tools-runtime-external.md).

## The built-in runtime

The internal runtime does what [What the agent sees and how often it may call](agent-tools-calls.md) describes: it sends the prompt and the tools to the model, runs the tools the model calls, sends the results back and asks again, until the model answers without a call. It has no repository, no files of its own and no program: everything it can do is what its **tools** give it. Which model answers is a matter of the provider of the agent (see the chapter on providers).

Nothing has to be installed for it. It needs a provider that works and, for some tools, a runner.

### Where each tool runs

The tools do their work **in the application**, except one:

| Tool | Where the work is done |
|------|------------------------|
| HTTP Request, Keenable Search, Tavily Search, MCP Client, GitHub MCP | In the application, which opens the connection (through the guard of outgoing requests) and nothing else is involved. |
| Postgres Tool, SQLite Tool | In the application, which connects to the database. |
| OpenArtifact MCP, Hand Over Tool | In the application, with no connection at all. |
| **Execute Command Tool** | In a **container of its own, started by the runner**. |

## The runner

The **runner** is a separate service of the installation that starts one container for each job and removes it afterwards. The application never runs the program of an Execute Command node or of an Execute Command Tool itself. The container has a read-only file system, no access to the data of the application, no secrets except those the node lists, no network unless it is allowed, and limits for time, memory and processes. The runner also runs the jobs of the **Code node**, and the coding agents of the next page.

Whether a program may run at all is decided by the **operator** of the instance with settings of the environment ([Execute Command, "When it is allowed"](node-code.md)):

| Setting of the operator | What it decides |
|-------------------------|-----------------|
| `OPENARTIFACT_CODE_NODES_ENABLED` | Whether Execute Command nodes and the Execute Command Tool run. Off by default. |
| `OPENARTIFACT_API_TOKEN` | An instance without an access token does not run them. |
| `OPENARTIFACT_CODE_RUNTIME` | `sandbox` (the default): every job goes to the runner, and without a runner it fails, never running inside the application. `unsandboxed`: as a child process of the application, for development only; the application warns at its start, and the Code node and the coding agents do not run then. |
| `OPENARTIFACT_CODE_NETWORK_ALLOWED` | Whether a node may ask for network access for its program. |
| `OPENARTIFACT_LLM_ALLOW_PRIVATE_NETWORKS` | Whether the tools that connect to a server or a database (MCP Client, Postgres Tool) may reach an address in the private network, and only when the node asks for it too. |
| `OPENARTIFACT_HTTP_ALLOW_PRIVATE_NETWORKS` | The same for the HTTP request **node**. The HTTP Request **tool** never opens a private address, whatever this says. |

When a tool cannot be built because of such a setting, the step fails **before the model is asked**, with a message that names the setting ([Execute Command tool](node-code-tool.md), "Typical mistakes"). If you are not the operator, ask the person who is.

## Which runtime for which job

- A question that is answered in text, a verdict, a summary, a decision with tools: the **internal** runtime. It is also the only choice when you need an answer format, a Hand Over tool, tool nodes, limits and a provider that you choose.
- A change of the files of a repository, a fix, a refactoring, a close reading that needs the whole code: **Claude Code** or **OpenCode** ([Claude Code and OpenCode](agent-tools-runtime-external.md)). They cannot use tool nodes.
- A step that is always the same program: an [Execute Command node](node-code.md), not an agent.

## Related

[Agent tools](agent-tools.md) · [Claude Code and OpenCode](agent-tools-runtime-external.md) · [Execute Command](node-code.md) · [The Code node](code-node.md) · [Agents and prompts](agents-and-prompts.md)
