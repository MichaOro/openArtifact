---
id: lookup-feature-index
title: Index of features
summary: The pages, settings areas and main concepts of OpenArtifact in groups, each with the handbook page or pages that explain it.
order: 2565
since: 0.1.0
tags: [features, areas, pages, concepts, lookup, index]
---

# Index of features

This page lists what the application has, by area, and where the handbook explains it. A feature of the application that you can open (a page, a window, a settings tab) is named as the application shows it. For a word you do not know, use the [Glossary](lookup-glossary.md); for a node, the [Index of node kinds](lookup-node-index.md); for a task you want to do, the [Task index](../task-index.md).

## Start here

| Feature | Page |
|---------|------|
| First sign-in, a first card, a first pipeline | [Getting started](../getting-started.md) |
| The main words and the order to read | [Handbook cover page](../index.md) |
| A first pipeline with two stages, step by step | [A first pipeline with two stages](../recipes-first-pipeline.md) |
| What each version brought | [Releases](../releases.md) |
| Why an agent sees only what you give it | [Explicit instead of implicit](../explicit-instead-of-implicit.md) |

## The board

| Feature | Page |
|---------|------|
| Board, lanes, cards, status, labels, pins, parents and children, search, archive, history | [Board and cards](../board-and-cards.md) |
| Card rules of a lane | [Card rules](../automation-card-rules.md) |
| Notifications, and limits on parallel starts | [Notifications and limits](../automation-notifications.md) |
| Deleting old executions and their data | [Retention rules](../automation-retention.md) |
| Comments of a card, the activity (tab History) | [The activity of a card and the change log of a definition](../execution-trace-activity.md) |

## Pipelines and actions

| Feature | Page |
|---------|------|
| The page **Pipeline**, its list and panel | [The pipelines page](../pipelines-page.md) |
| The pipeline editor | [Pipelines and the pipeline editor](../pipelines.md), [The pipeline editor](../pipelines-editor.md) |
| Stages, actions, Pipeline node, Complete | [The nodes of a pipeline](../pipelines-nodes.md) |
| Order of a run, what a failure does | [The way through a pipeline](../pipelines-order.md) |
| Draft, check before publishing, versions | [Draft, versions and publishing](../pipelines-versions.md) |
| Start a pipeline | [Starting a pipeline](../pipelines-starting.md) |
| Dry run, observe mode | [Dry run and observe mode](../pipelines-dry-run.md) |
| Canvas, ports, connections, keyboard, saving | [Graph editor](../graph-editor.md), [The editor screen](../graph-editor-screen.md), [Connections and ports](../graph-editor-connections.md), [Keyboard and mouse](../graph-editor-keys.md), [Saving, drafts and the check](../graph-editor-saving.md) |
| The text notation of a pipeline | [The text notation](../graph-editor-notation.md) |
| The page **Actions**, action definitions | [Actions and action definitions](../actions.md), [The list of actions](../actions-list.md) |
| The action editor, Trigger and Output | [The action editor](../actions-editor.md), [Inputs and outputs of an action](../actions-inputs-outputs.md) |
| Versions of an action definition | [Draft and published versions of an action definition](../actions-versions.md) |
| Guard actions | [Guard actions](../actions-guard-actions.md) |
| Failures of nodes and actions | [When a node or an action fails](../actions-failures.md) |

## Nodes

| Feature | Page |
|---------|------|
| Run a command or script, If, Switch, Timer, loops | [Execution nodes](../execution-nodes.md), [Conditions in detail](../execution-nodes-conditions.md), [Failures and their kinds](../execution-nodes-failures.md) |
| The Code node | [The Code node](../code-node.md) |
| Edit Fields, lists, the card, files | [Data and transformation nodes](../data-nodes.md), [Edit Fields in three modes](../edit-fields.md), [Lists and loops](../lists-and-loops.md) |
| HTTP request, GitHub, Postgres | [Integration nodes](../integration-nodes.md), [The guard of outgoing requests](../integration-nodes-outgoing-guard.md) |
| Every node kind in one table | [Index of node kinds](lookup-node-index.md) |

## Agents and models

| Feature | Page |
|---------|------|
| The page **Agents**, the agent editor | [Agents and artificial intelligence](../agents.md), [The agents page and the agent editor](../agents-definitions.md) |
| Prompts, inputs, answers, rounds | [Agents and prompts](../agents-and-prompts.md), [Inputs of an agent](../agents-inputs.md), [The answer of an agent](../agents-answer.md), [The loop of an agent](../agents-loop.md) |
| Catching a lazy agent | [Catching a lazy agent](../lazy-agent.md) |
| Runtimes, tools, external coding agents | [Agent runtimes and tools](../agent-tools.md), [Agent runtimes](../agent-tools-runtime.md), [External coding agents](../agents-external.md) |
| The page **LLM providers**, models | [LLM providers and models](../llm-providers.md), [Adding a provider](../llm-providers-setup.md), [Models and how one is chosen](../llm-providers-models.md) |

## Data between nodes

| Feature | Page |
|---------|------|
| Variables, references, run context | [Variables, expressions and run context](../expressions.md), [Variables and references](../variables-and-references.md), [The syntax of a reference](../expressions-syntax.md) |
| Output, data, files, sizes | [Passing data between nodes](../passing-data.md), [Sizes and limits of data](../passing-data-limits.md) |

## Guards

| Feature | Page |
|---------|------|
| The page **Guards**, the guard editor | [Guards and automation](../guards.md), [The guard editor](../guards-editor.md) |
| The inputs of a guard's action where it is attached, their checks | [The inputs of a guard's action](../guards-inputs.md) |
| Conditions, consequences, runs | [Conditions and facts](../guards-conditions.md), [Consequences](../guards-consequences.md), [How a guard works in a run](../guards-runs.md) |

## Executions

| Feature | Page |
|---------|------|
| The page **Executions**, states, queue | [Executions and monitoring](../executions.md), [The states of an execution](../executions-states.md), [The queue and the limits of a run](../executions-queue.md) |
| One execution, its flow and steps | [The page of one execution](../executions-detail.md), [Execution trace and activity](../execution-trace.md) |
| Stop, rerun, delete, emergency stop | [Stop, rerun and delete](../executions-control.md) |
| What is kept and for how long | [What is kept and for how long](../executions-retention.md), [What the trace keeps and hides](../execution-trace-limits.md) |

## The assistant, the API and security

| Feature | Page |
|---------|------|
| The assistant panel and its settings | [The application assistant](../assistant.md), [Settings of the assistant](../assistant-settings.md) |
| REST API, MCP server | [REST API and MCP](../api.md), [The MCP server](../api-mcp.md) |
| The page **Credentials**, secrets, sign-in | [Credentials and security](../security.md), [The credentials page](../security-credentials.md), [Sign-in and access](../security-access.md) |
| Settings areas | [Settings areas](../references-settings.md) |

## Running the installation

| Feature | Page |
|---------|------|
| Installing, starting, the health check | [Operation and administration](../operation.md), [Installing and starting](../operation-install.md) |
| Environment variables (`OPENARTIFACT_...`) | [The settings of the environment](../operation-config.md), [Settings for code, HTTP and coding agents](../operation-config-code.md) |
| Instance settings and personal settings | [Instance settings and personal settings](../operation-settings.md) |
| Backup, restore, moving an installation | [Data and backups](../operation-backup.md) |
| Updating the application | [Updating](../operation-update.md) |
| Commands of the program, the log, keeping the database small | [Maintenance](../operation-maintenance.md) |
| A reverse proxy in front of the application | [Behind a reverse proxy](../operation-proxy.md) |

## Examples and problems

| Feature | Page |
|---------|------|
| Worked examples | [Worked examples and solution recipes](../recipes.md) |
| Troubleshooting and the index of messages | [Troubleshooting](../troubleshooting.md), [Index of messages](../troubleshooting-messages.md) |
| Limits, formats, glossary, search words | [Technical references and glossary](../references.md), [Numeric limits](../references-limits.md), [Formats and notation](../references-formats.md), [Glossary](lookup-glossary.md), [Search words and other names](lookup-search-words.md) |
