---
id: agent-tools-which
title: Which tool for which job
summary: A table from the job you want an agent to do to the tool kind that does it, with the questions that decide between close neighbours.
order: 1206
since: 0.1.0
tags: [agent tools, choosing, search, database, http, mcp, hand over]
---

# Which tool for which job

Every tool is a node connected to the **Tools** port of an agent. This page helps you pick the kind. What a tool can change is on [Reading and writing tools](agent-tools-writes.md).

## From the job to the tool

| The agent should ... | Tool | Why this one |
|----------------------|------|--------------|
| Open a web page or a file at a known address | [HTTP Request](node-http-tool.md) | Reads only (`GET`, `HEAD`); the address comes from the model. |
| Search the web and read what it finds | [Keenable Search](node-keenable-search.md) or [Tavily Search](node-tavily-tool.md) | Both search and read pages. Choose the one you have an account for. |
| Run a program, a script, a calculation | [Execute Command Tool](node-code-tool.md) | A container of its own, with the limits of the operator. |
| Read or change a PostgreSQL database | [Postgres Tool](node-postgres-tool.md) | A fixed statement with parameters; changes only with **Allow changes**. |
| Read the data of OpenArtifact itself | [SQLite Tool](node-sqlite-tool.md) | Reads the views of the application's own data. |
| Return a structured document to the run | [Hand Over Tool](node-handover-tool.md) | The fields you define become the document. |
| Use the tools of any MCP server | [MCP Client](node-mcp-tool.md) | The server declares its tools; you choose which are offered. |
| Work with a GitHub repository, issues or pull requests | [GitHub MCP](node-github-tool.md) | Offers GitHub's tools; reading unless **Allow writes** is on. |
| Read or change cards, artifacts and files of this instance | [OpenArtifact MCP](node-openartifact-tool.md) | The board's own tools; nothing deletes. |

## Close neighbours

- **HTTP Request or a search tool?** Use HTTP Request when you know the address. Use a search tool when the agent must find the address first.
- **Execute Command Tool or a Code node?** A tool is called by the agent when it decides to, with values it chooses. A Code node runs at a fixed place in the pipeline. If the step is always the same, use the node.
- **Postgres Tool or MCP Client with a database server?** The Postgres tool has one fixed statement you wrote, so the model supplies only parameters. A database server over MCP lets the model write its own statements.
- **Hand Over Tool or the answer of the agent?** The answer is text. Use a Hand Over tool when the next node needs named fields.
- **Tool or ordinary node?** If you know the step must happen, put a node in the pipeline. Give the agent a tool only for what it should decide.

## Related

[Agent tools](agent-tools.md) · [What the agent sees and how often it may call](agent-tools-calls.md) · [Agent runtimes](agent-tools-runtime.md)
