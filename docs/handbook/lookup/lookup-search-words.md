---
id: lookup-search-words
title: Search words and other names
summary: Words other tools and people use for the things of OpenArtifact, such as job, task, flow chart, secret key or LLM, with the word the handbook uses and the page to read, and what the product does not have.
order: 2580
since: 0.1.0
tags: [search, synonyms, alternative names, job, task, cron, webhook, api key, llm, log, lookup]
---

# Search words and other names

You may look for a thing under the name you know from another tool. This page maps such names to the word the handbook and the editor use, and says plainly when the product does not have the thing. The handbook's own word is in bold; read the page beside it. The search of the assistant weighs the title and the summary of a page most, so the handbook's own word is the better search word ([The handbook as the assistant's knowledge](../assistant-handbook.md)).

## Work and structure

| You may type | In the handbook | Page |
|--------------|-----------------|------|
| task, ticket, issue, to-do, item, story, note | **card** (also called artifact) | [Board and cards](../board-and-cards.md) |
| kanban, column, swimlane, status column | **lane** | [Board and cards](../board-and-cards.md) |
| tag, category | **label** | [Board and cards](../board-and-cards.md) |
| flow chart, flowchart, diagram, graph, process, automation | **pipeline** | [Pipelines and the pipeline editor](../pipelines.md) |
| canvas, whiteboard, designer, drawing | **canvas** of the graph editor | [Graph editor](../graph-editor.md) |
| phase, step of a pipeline | **stage** | [The nodes of a pipeline](../pipelines-nodes.md) |
| block, module, box, operator | **node** | [Index of node kinds](lookup-node-index.md) |
| function, procedure, macro, reusable part, sub-flow | **action definition** | [Actions and action definitions](../actions.md) |
| call another pipeline, nested pipeline | **Pipeline** node | [The nodes of a pipeline](../pipelines-nodes.md) |
| copy a node, clone, duplicate | **copy** and paste on the canvas | [Working with nodes](../graph-editor-nodes.md) |
| shortcut, hotkey, keyboard | **Keyboard** and mouse | [Keyboard and mouse](../graph-editor-keys.md) |

## Starting and testing

| You may type | In the handbook | Page |
|--------------|-----------------|------|
| run now, launch, kick off, execute | **Start processing** | [Starting a pipeline](../pipelines-starting.md) |
| cancel, abort, kill, halt | **Stop processing** | [Stop, rerun and delete](../executions-control.md) |
| test, simulate, rehearsal, sandbox mode | **dry run** | [Dry run and observe mode](../pipelines-dry-run.md) |
| shadow mode, canary, try on real data | **observe** mode | [Dry run and observe mode](../pipelines-dry-run.md) |
| deploy, activate, release, go live | **publish** | [Draft, versions and publishing](../pipelines-versions.md) |
| rollback, previous version, restore | **version** | [Draft, versions and publishing](../pipelines-versions.md) |
| undo, redo | no undo in the editor; **delete** is final | [Graph editor](../graph-editor.md) |
| cron, schedule, recurring, every night, every hour | **schedule**: the product has none | [Starting a pipeline](../pipelines-starting.md) |
| webhook, incoming call, callback, start on an event, when a card moves | **webhook**: the product has none, and moving a card starts nothing | [Starting a pipeline](../pipelines-starting.md) |
| job, batch, queue of jobs | **execution**; a waiting start is **queued** | [The queue and the limits of a run](../executions-queue.md) |
| parallel, concurrency, throttle, rate limit of runs | **Limit parallel executions** | [The queue and the limits of a run](../executions-queue.md) |

## Nodes and logic

| You may type | In the handbook | Page |
|--------------|-----------------|------|
| if, else, branch, decision, condition | **If** | [If](../node-if.md) |
| switch, case, route, multi-way branch | **Switch** | [Switch](../node-switch.md) |
| loop, iterate, foreach, map over a list | **For Each** | [For Each](../node-for-each.md) |
| while, until, retry loop, repeat until | **Repeat** | [Repeat](../node-repeat.md) |
| wait, sleep, delay, pause | **Timer** | [Timer](../node-timer.md) |
| script, python, snippet, custom code | **Code** | [The Code node](../code-node.md) |
| shell, bash, command line, terminal | **Execute Command** | [Execute Command](../node-code.md) |
| REST, curl, fetch, API call, URL, request | **HTTP request** | [HTTP request](../node-http.md) |
| SQL, database, query, rows | **Postgres** | [Postgres](../node-postgres.md) |
| set variable, assign, map fields, transform, JSON edit | **Edit Fields** | [Edit Fields in three modes](../edit-fields.md) |
| array, list, split, explode | **Split List** | [The Split List node](../node-split-list.md) |
| merge, combine, collect, aggregate | **Join List** | [The Join List node](../node-join-list.md) |
| files, attachment, upload, scratch space | **Workbench** | [The Workbench node](../node-workbench.md) |
| comment on a card, change a card, create a card | **Artifact** node | [The Artifact node and the comments of a card](../node-artifact.md) |
| GitHub issue, pull request, repository | **GitHub** | [GitHub](../node-github.md) |
| expression, template, placeholder, interpolation, merge field | **reference** (`${...}`) | [Variables and references](../variables-and-references.md) |
| environment variable, env | **variable** | [Variables](../expressions-variables.md) |
| error handling, try and catch, fallback, on error | **If the node fails** and **Retry on fail** | [When a node or an action fails](../actions-failures.md) |
| exception, error code, error type | **failure kind** | [Failures and their kinds](../execution-nodes-failures.md) |

## Models and agents

| You may type | In the handbook | Page |
|--------------|-----------------|------|
| LLM, AI, GPT, language model, chat model, OpenAI | **model** and **provider** | [LLM providers and models](../llm-providers.md) |
| API endpoint of a model, OpenRouter, my own server | **provider** | [Adding a provider](../llm-providers-setup.md) |
| bot, assistant, copilot, chatbot | **agent** (in a pipeline) and **assistant** (the chat panel) | [Agents and artificial intelligence](../agents.md) |
| instructions, persona, system message | **system prompt** | [Agents and prompts](../agents-and-prompts.md) |
| structured output, JSON schema, fields of an answer | **answer format** | [The answer of an agent](../agents-answer.md) |
| plugin, function calling, skill, ability | **tool** | [Agent runtimes and tools](../agent-tools.md) |
| coding agent, Claude Code, OpenCode, CLI agent | **runtime** | [Agent runtimes](../agent-tools-runtime.md) |
| Model Context Protocol, MCP server | **MCP** | [The MCP server](../api-mcp.md) |
| token usage, cost | **Token budget**; there is no cost page | [The loop of an agent](../agents-loop.md) |
| chat help, ask the application | **assistant** | [The application assistant](../assistant.md) |

## Security and access

| You may type | In the handbook | Page |
|--------------|-----------------|------|
| secret key, API key, password, access key, token of a service | **credential** | [The credentials page](../security-credentials.md) |
| secret in a setting, hide a password | **secret** reference | [Secrets in references](../security-secret-references.md) |
| bearer token, programmatic access, personal access token | **access token** | [Getting in: tokens and checks](../api-access.md) |
| login, sign in, SSO, single sign-on | **sign-in** | [Sign-in and access](../security-access.md) |
| users, roles, permissions, teams, accounts | **rights**: one level, no roles or teams | [Sign-in and access](../security-access.md) |
| encryption, vault, key store | **stored** credentials | [How credentials are stored](../security-storage.md) |
| container, docker, isolation, jail | **runner** and **container** | [Protection while running](../security-running.md) |

## Looking back and keeping order

| You may type | In the handbook | Page |
|--------------|-----------------|------|
| log, logs, console, output history, debug | **step** of an **execution** | [Reading the steps of an execution](../execution-trace-steps.md) |
| log viewer, log file | **log viewer**: the product has none | [Live updates and monitoring](../executions-monitoring.md) |
| dashboard, metrics, charts, usage statistics | **dashboard**: the product has none | [Live updates and monitoring](../executions-monitoring.md) |
| trace, what happened, where did it fail | **trace** | [Following a failure](../execution-trace-find.md) |
| who changed it, history of a card, change history | **activity** | [The activity of a card and the change log of a definition](../execution-trace-activity.md) |
| alert, popup, toast, message at the corner | **notification** | [Notifications and limits](../automation-notifications.md) |
| watchdog, monitor, circuit breaker, safety net | **guard** | [What a guard is](../guards-basics.md) |
| if this then that, board automation, auto-move, auto-archive | **card rule** | [Card rules](../automation-card-rules.md) |
| cleanup, purge, vacuum, disk space, delete old runs | **retention** | [What is kept and for how long](../executions-retention.md) |
| REST API, endpoint, swagger, OpenAPI | **API** | [REST API and MCP](../api.md) |
| what is new, changelog, release notes | **releases** | [Releases](../releases.md) |
| update, upgrade, new version of the application, new image | **update** | [Updating](../operation-update.md) |
| install, set up, self-host, docker compose | **installation** | [Installing and starting](../operation-install.md) |
| backup, copy of the data, restore a backup, move to another server | **backup** | [Data and backups](../operation-backup.md) |
| environment variable, .env, configuration | **settings of the environment** | [The settings of the environment](../operation-config.md) |
| server log, log level, standard output | **log** of the application | [Maintenance](../operation-maintenance.md) |
| nginx, reverse proxy, HTTPS in front | **reverse proxy** | [Behind a reverse proxy](../operation-proxy.md) |
| stuck, hangs, does not start, error message | **troubleshooting** | [Troubleshooting](../troubleshooting.md) |
| manual, help, docs | **handbook** | [The handbook as the assistant's knowledge](../assistant-handbook.md) |

## Related pages

[Glossary](lookup-glossary.md), [Index of features](lookup-feature-index.md), [Task index](../task-index.md).
