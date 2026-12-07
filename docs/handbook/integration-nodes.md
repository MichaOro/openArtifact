---
id: integration-nodes
title: Integration nodes
summary: The nodes that reach outside the run (HTTP request, GitHub, Postgres) or into the application's own data (SQLite), how to choose between them, what they share, and which page describes which one.
order: 1000
since: 0.1.0
tags: [integration, http, github, postgres, sqlite, credentials, secrets, outgoing requests, guard]
---

# Integration nodes

Most nodes work on what is already in the run: the card, variables, the results of earlier nodes. An **integration node** reaches outside that: it sends a request to a web service, asks GitHub, runs a statement on a database, or reads the application's own data. Four kinds belong here.

| Kind (menu group) | What it does | Page |
|-------------------|--------------|------|
| **HTTP request** (Core, stored as `http`) | One request to any web address. | [HTTP request](node-http.md) |
| **GitHub** (Apps and data, `github`) | One call of the GitHub API: read repositories, issues, pull requests, files and releases; write comments, issues, files and more behind switches. | [GitHub](node-github.md) |
| **Postgres** (Apps and data, `postgres`) | One SQL statement on a PostgreSQL database, read-only unless you allow changes. | [Postgres](node-postgres.md) |
| **SQLite** (Apps and data, `sqlite`) | One read-only statement on the application's own data. Only in a guard action. | [SQLite](node-sqlite.md) |

## The words of the chapter

- **Credential** and **secret**: a value kept by the application, such as a token or a connection URL, and used by name. A node keeps only the name. How a secret is stored is the subject of the pages on credentials; the pages here say only which kind of secret each node needs and how the node refers to it.
- **Operator**: the person who runs the instance and sets its environment variables, for example whether nodes may call addresses inside the network.
- **Guard of outgoing requests**: the check every call to an address goes through ([The guard of outgoing requests](integration-nodes-outgoing-guard.md)). Do not confuse it with a **guard** of a pipeline, which watches runs.
- **Switch**: a setting that must be turned on before a node writes (**Allow changes** of Postgres, the **Allow ...** switches of GitHub).

## Which node for which job

| Job | Use |
|-----|-----|
| Call a web service that has an address and no node of its own | [HTTP request](node-http.md) |
| Do something on GitHub | [GitHub](node-github.md) (HTTP request only for a call it does not offer) |
| Read or write rows in a database of your own | [Postgres](node-postgres.md) |
| Ask about cards, lanes, runs or steps of this application inside a guard | [SQLite](node-sqlite.md) |
| Let an agent choose what to call | A tool of the agent ([Agent runtimes and tools](agent-tools.md)) |

## What the nodes have in common

- **They leave a step with output, data and a failure kind.** A later node reads `${(Name).output}` and `${(Name).data.key}` ([Variables and references](variables-and-references.md)); a failure has a reason and one of the kinds of [Failures and their kinds](execution-nodes-failures.md).
- **They may be tried again.** **Retry on fail** repeats the node; a write that is repeated can happen twice ([When a node or an action fails](actions-failures.md)).
- **A node that writes is skipped in a dry run.** HTTP request with a method other than GET, GitHub with a writing operation, Postgres with **Allow changes** ([Dry run and observe mode](pipelines-dry-run.md)).
- **The result is searched for secrets.** A value that came from a secret is replaced by `***` in the result and in the reason.
- **Time is limited.** **Timeout (seconds)** is 1 to 120 on all of them, 30 by default.

## The pages of this chapter

- [The guard of outgoing requests](integration-nodes-outgoing-guard.md): which addresses are refused, what the operator allows, limits, messages.
- [HTTP request](node-http.md): one request, status and body, secrets in headers, examples.
- [GitHub](node-github.md): the overview, the credential, the shapes of the results and the last operations.
- [GitHub, reading operations](node-github-read.md): every operation that only reads, with examples.
- [GitHub, writing operations](node-github-write.md): every operation that changes something, the switches and what no operation does.
- [Postgres](node-postgres.md): read and write statements, values, rows, limits.
- [SQLite](node-sqlite.md): the views of the application's data and what the node may not do.

## I want to ...

| I want to ... | Page and section |
|---------------|------------------|
| Call a web address and use the answer | [HTTP request](node-http.md), "Example: look up an item with a token" |
| Send a stored token in a header | [HTTP request](node-http.md), "Before you start" |
| Know why my call to an address in my network is refused | [The guard of outgoing requests](integration-nodes-outgoing-guard.md), "What the operator can allow" |
| Read an issue, a file or a list from GitHub | [GitHub, reading operations](node-github-read.md) |
| Comment on an issue or open a pull request | [GitHub, writing operations](node-github-write.md), "The switches" |
| Find out which token the GitHub node needs | [GitHub](node-github.md), "Before you start" |
| Read rows from a database | [Postgres](node-postgres.md), "Example: read the open tickets" |
| Change rows in a database | [Postgres](node-postgres.md), "Example: change data" |
| Count the cards in a lane inside a guard | [SQLite](node-sqlite.md), "Example: count the cards of each lane" |
| Find the message a step shows | The section "Typical mistakes" of the page of the node |
