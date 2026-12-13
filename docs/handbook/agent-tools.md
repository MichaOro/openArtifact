---
id: agent-tools
title: Agent runtimes and tools
summary: What a tool is for an agent, the words used in this chapter, and a map of the pages about tool calls, writing, choosing a tool, runtimes and every kind of tool.
order: 1200
since: 0.1.0
tags: [agent tools, tools port, tool node, runtime, mcp, chapter]
---

# Agent runtimes and tools

An agent answers with a model. A **tool** lets it also do something: open a page, search, query a database, run a program, hand a document to the run. A tool is a node that you connect to the **Tools** port of the agent. The agent sees the tools as a list and decides itself when to call which.

## Words of this chapter

| Word | Meaning |
|------|---------|
| **Tool node** | A node of a kind from the table below, connected to the Tools port of an agent. |
| **Tool call** | One request of the model to use a tool, with arguments. |
| **Runtime** | Where the agent runs: OpenArtifact itself, Claude Code or OpenCode. |
| **Runner** | The service that starts the containers for programs and coding agents. |
| **Allow writes** | The switch of a tool that decides whether it may change something. |

## Pages of this chapter

- [What the agent sees and how often it may call](agent-tools-calls.md): names, descriptions, limits, failures.
- [Reading and writing tools](agent-tools-writes.md): what can change something and what a dry run does.
- [Which tool for which job](agent-tools-which.md): choose a kind.
- [Agent runtimes](agent-tools-runtime.md): internal runtime and the runner.
- [Claude Code and OpenCode](agent-tools-runtime-external.md): the coding-agent runtimes.

One page per kind of tool: [HTTP Request](node-http-tool.md), [Execute Command Tool](node-code-tool.md), [Postgres Tool](node-postgres-tool.md), [SQLite Tool](node-sqlite-tool.md), [Keenable Search](node-keenable-search.md), [Hand Over Tool](node-handover-tool.md), [MCP Client](node-mcp-tool.md), [GitHub MCP](node-github-tool.md), [OpenArtifact MCP](node-openartifact-tool.md), [Tavily Search](node-tavily-tool.md).

## I want to ...

| I want to ... | Page and section |
|---------------|------------------|
| Pick a tool for a job | [Which tool for which job](agent-tools-which.md) |
| Keep an agent from changing things | [Reading and writing tools](agent-tools-writes.md) |
| Understand a failed tool call | [What the agent sees](agent-tools-calls.md), "When a call goes wrong" |
| Limit how often an agent calls | [What the agent sees](agent-tools-calls.md), "How often an agent may call" |
| Let an agent work on a repository | [Claude Code and OpenCode](agent-tools-runtime-external.md) |
| Find out why a program tool will not run | [Agent runtimes](agent-tools-runtime.md), "The runner" |

## Related

[Agents and prompts](agents-and-prompts.md)
