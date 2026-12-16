---
id: index
title: OpenArtifact Handbook
summary: Cover page and table of contents of the OpenArtifact handbook, with how the handbook is organised and how the assistant reads it.
order: 0
since: 0.1.0
handbook_version: 0.7.0 # x-release-please-version
---

# OpenArtifact Handbook

This handbook explains how OpenArtifact works and how to use it. It is written for people and for the in-app assistant. It describes the application as it is built: what a page says exists was checked against the code, and what is not built is said to be missing.

## Contents

Start with [Getting started](getting-started.md) and [Board and cards](board-and-cards.md) if you are new. Use the task index when you know what you want to do but not where it is described. The numbered reference chapters begin at 5; the pages in this list are the tutorials and first steps that come before them.

### Tutorials and first steps

- [Getting started](getting-started.md): sign in, make a first card, build a first pipeline, start it and find out why it failed.
- [Board and cards](board-and-cards.md): lanes, status, labels, pins, parents and children, search, archive and history.
- [Task index](task-index.md): "I want to ..." and the page that answers it.
- [Variables and references](variables-and-references.md): how a node reads the card, variables and results of other nodes, how JSON travels between nodes, and what the errors say.
- [Explicit instead of implicit](explicit-instead-of-implicit.md): what an agent sees and what it does not.
- [The Code node](code-node.md): run a small Python script, hand on text, values and files.
- [Declared values and files of the Code node](code-node-declared-values.md): name what a Code node takes in and hands back, draw it in the Mapping tab.
- [Lists and loops](lists-and-loops.md): make a list, go through it with For Each, repeat with Repeat.
- [Edit Fields in three modes](edit-fields.md): set variables as lines, as one JSON object or as one text.
- [Agents and prompts](agents-and-prompts.md): put the card into the prompt of an agent, give its tools the number, and read a run.
- [Catching a lazy agent](lazy-agent.md): check that an agent got its input and did real work.
- [Releases](releases.md): what each version brought and what to do when you update.

## 5 Pipelines and the pipeline editor

- [Pipelines and the pipeline editor](pipelines.md)
- [The pipelines page](pipelines-page.md)
- [The pipeline editor](pipelines-editor.md)
- [The nodes of a pipeline](pipelines-nodes.md)
- [The way through a pipeline](pipelines-order.md)
- [Draft, versions and publishing](pipelines-versions.md)
- [Starting a pipeline](pipelines-starting.md)
- [Dry run and observe mode](pipelines-dry-run.md)
- [Pipeline messages and limits](pipelines-mistakes.md)

## 6 Graph editor

- [Graph editor](graph-editor.md)
- [The editor screen](graph-editor-screen.md)
- [Working with nodes](graph-editor-nodes.md)
- [Connections and ports](graph-editor-connections.md)
- [Keyboard and mouse](graph-editor-keys.md)
- [The Mapping tab](graph-editor-mapping.md)
- [Saving, drafts and the check](graph-editor-saving.md)
- [The text notation](graph-editor-notation.md)

## 7 Actions and action definitions

- [Actions and action definitions](actions.md)
- [The list of actions](actions-list.md)
- [The action editor](actions-editor.md)
- [When a node or an action fails](actions-failures.md)
- [Inputs and outputs of an action](actions-inputs-outputs.md)
- [Draft and published versions](actions-versions.md)
- [Guard actions](actions-guard-actions.md)
- [Typical mistakes and limits of actions](actions-mistakes.md)

## 8 Execution nodes

- [Execution nodes](execution-nodes.md)
- [Failures and their kinds](execution-nodes-failures.md)
- [Conditions in detail](execution-nodes-conditions.md)
- [Code](node-script.md)
- [Execute Command](node-code.md)
- [If](node-if.md)
- [Switch](node-switch.md)
- [Timer](node-timer.md)
- [For Each](node-for-each.md)
- [Repeat](node-repeat.md)
- [Wait for children](node-wait-children.md)

## 9 Data and transformation nodes

- [Data and transformation nodes](data-nodes.md)
- [The Edit Fields node](node-set.md)
- [The Artifact node and the comments of a card](node-artifact.md)
- [The Artifact node: Operator and Resource](node-artifact-operations.md)
- [Artifact node: create, change, archive and delete cards](node-artifact-cards.md)
- [The Build Context node](node-context.md)
- [The Split List node](node-split-list.md)
- [The Join List node](node-join-list.md)
- [The Workbench node](node-workbench.md)

## 10 Integration nodes

- [Integration nodes](integration-nodes.md)
- [The guard of outgoing requests](integration-nodes-outgoing-guard.md)
- [HTTP request](node-http.md)
- [GitHub](node-github.md)
- [GitHub, reading operations](node-github-read.md)
- [GitHub, writing operations](node-github-write.md)
- [Postgres](node-postgres.md)
- [SQLite](node-sqlite.md)

## 11 Agents and artificial intelligence

- [Agents and artificial intelligence](agents.md)
- [The agents page and the agent editor](agents-definitions.md)
- [The Agent node](node-agent.md)
- [Inputs of an agent](agents-inputs.md)
- [The answer of an agent](agents-answer.md)
- [The loop of an agent](agents-loop.md)
- [What the execution shows of an agent](agents-run.md)
- [External coding agents](agents-external.md)
- [The target of a branch](agents-external-target.md)
- [External agents through your own gateway](agents-external-gateway.md)
- [Agent messages and limits](agents-mistakes.md)

## 12 Agent runtimes and tools

- [Agent runtimes and tools](agent-tools.md)
- [What the agent sees and how often it may call](agent-tools-calls.md)
- [Reading and writing tools](agent-tools-writes.md)
- [Which tool for which job](agent-tools-which.md)
- [Agent runtimes](agent-tools-runtime.md)
- [Claude Code and OpenCode](agent-tools-runtime-external.md)
- [HTTP Request tool](node-http-tool.md)
- [Execute Command tool](node-code-tool.md)
- [Postgres tool](node-postgres-tool.md)
- [SQLite tool](node-sqlite-tool.md)
- [Keenable Search](node-keenable-search.md)
- [Hand Over tool](node-handover-tool.md)
- [MCP Client](node-mcp-tool.md)
- [GitHub MCP](node-github-tool.md)
- [GitHub MCP, reading code from a local copy](node-github-tool-copy.md)
- [OpenArtifact MCP](node-openartifact-tool.md)
- [Tavily Search](node-tavily-tool.md)

## 13 LLM providers and models

- [LLM providers and models](llm-providers.md)
- [Adding a provider](llm-providers-setup.md)
- [Models and how one is chosen](llm-providers-models.md)
- [When a request fails](llm-providers-errors.md)

## 14 Variables, expressions and run context

- [Variables, expressions and run context](expressions.md)
- [The syntax of a reference](expressions-syntax.md)
- [Where references work](expressions-where.md)
- [The run context](expressions-context.md)
- [Variables](expressions-variables.md)
- [Writing references in the editor](expressions-editor.md)
- [Errors of references](expressions-errors.md)

## 15 Passing data between nodes

- [Passing data between nodes](passing-data.md)
- [Output text and data](passing-data-text.md)
- [Files](passing-data-files.md)
- [Comments and card fields](passing-data-card.md)
- [Actions, stages and loops](passing-data-boundaries.md)
- [Sizes and limits of data](passing-data-limits.md)

## 16 Guards and automation

- [Guards and automation](guards.md)
- [What a guard is](guards-basics.md)
- [The guard editor](guards-editor.md)
- [The inputs of a guard's action](guards-inputs.md)
- [Conditions and facts](guards-conditions.md)
- [Consequences](guards-consequences.md)
- [How a guard works in a run](guards-runs.md)
- [Guard messages and limits](guards-mistakes.md)
- [Card rules](automation-card-rules.md)
- [Retention rules](automation-retention.md)
- [Notifications and limits](automation-notifications.md)

## 17 Executions and monitoring

- [Executions and monitoring](executions.md)
- [The list of executions](executions-list.md)
- [The states of an execution](executions-states.md)
- [The page of one execution](executions-detail.md)
- [Stop, rerun and delete](executions-control.md)
- [The queue and the limits of a run](executions-queue.md)
- [What is kept and for how long](executions-retention.md)
- [Live updates and monitoring](executions-monitoring.md)
- [Messages and limits of executions](executions-mistakes.md)

## 18 Execution trace and activity

- [Execution trace and activity](execution-trace.md)
- [Reading the steps of an execution](execution-trace-steps.md)
- [The rounds of an agent in the trace](execution-trace-rounds.md)
- [The activity of a card and the change log of a definition](execution-trace-activity.md)
- [What the trace keeps and hides](execution-trace-limits.md)
- [Following a failure](execution-trace-find.md)

## 19 The application assistant

- [The application assistant](assistant.md)
- [Using the assistant](assistant-use.md)
- [Settings of the assistant](assistant-settings.md)
- [The tools of the assistant](assistant-tools.md)
- [What the assistant may change](assistant-writes.md)
- [Starting a pipeline from the assistant](assistant-start.md)
- [The handbook as the assistant's knowledge](assistant-handbook.md)
- [Typical messages of the assistant](assistant-mistakes.md)

## 20 REST API and MCP

- [REST API and MCP](api.md)
- [Getting in: tokens and checks](api-access.md)
- [Cards, lanes and comments](api-cards.md)
- [Pipelines, runs and executions](api-runs.md)
- [Errors and status codes](api-errors.md)
- [The full reference and other resources](api-reference.md)
- [The MCP server](api-mcp.md)
- [The tools of the MCP server](api-mcp-tools.md)

## 21 Credentials and security

- [Credentials and security](security.md)
- [The credentials page](security-credentials.md)
- [Credential types](security-credential-types.md)
- [Secrets in references](security-secret-references.md)
- [How credentials are stored](security-storage.md)
- [Sign-in and access](security-access.md)
- [Protection while running](security-running.md)
- [Security messages and what is not done](security-mistakes.md)

## 22 Operation and administration

- [Operation and administration](operation.md)
- [Installing and starting](operation-install.md)
- [The settings of the environment](operation-config.md)
- [Settings for code, HTTP and coding agents](operation-config-code.md)
- [Instance settings and personal settings](operation-settings.md)
- [Data and backups](operation-backup.md)
- [Updating](operation-update.md)
- [Maintenance](operation-maintenance.md)
- [Behind a reverse proxy](operation-proxy.md)

## 23 Worked examples and solution recipes

- [Worked examples and solution recipes](recipes.md)
- [A first pipeline with two stages](recipes-first-pipeline.md)
- [Fetch JSON from an external API](recipes-external-api.md)
- [Carry one JSON object through several nodes](recipes-json-between-nodes.md)
- [Handle failures](recipes-error-paths.md)
- [Read rows from PostgreSQL](recipes-postgres.md)
- [Read GitHub issues and answer them](recipes-github-issues.md)
- [An agent that looks into a repository](recipes-repository-agent.md)
- [Several agents, each with its own job](recipes-several-agents.md)
- [An automatic code check for a pull request](recipes-code-check.md)
- [Protect an automatic run with guards](recipes-guarded-run.md)

## 24 Troubleshooting

- [Troubleshooting](troubleshooting.md)
- [Diagnosing a problem](troubleshooting-diagnose.md)
- [The pipeline does not start](troubleshooting-starting.md)
- [A run fails, stops or hangs](troubleshooting-runs.md)
- [A value is empty, wrong or missing](troubleshooting-data.md)
- [An agent does not do what it should](troubleshooting-agents.md)
- [The editor will not connect, publish or keep a change](troubleshooting-editor.md)
- [A call to the outside fails](troubleshooting-connections.md)
- [Index of messages](troubleshooting-messages.md)

## 25 Technical references and glossary

- [Technical references and glossary](references.md)
- [Numeric limits](references-limits.md)
- [Numeric limits of nodes, tools, agents and guards](references-limits-nodes.md)
- [Settings areas](references-settings.md)
- [Formats and notation](references-formats.md)
- [Index of node kinds](lookup/lookup-node-index.md)
- [Index of features](lookup/lookup-feature-index.md)
- [Glossary](lookup/lookup-glossary.md)
- [Search words and other names](lookup/lookup-search-words.md)

## How this handbook is organised

Every page is one file in the folder `docs/handbook/` of the repository and starts with a short header: an `id` (the file name without `.md`), a `title`, a one-line `summary`, an `order` and the version `since` which the page describes. A page is complete in itself: it names the words it uses and does not need another page to be understood. Links to other pages are for further reading.

- **Words.** The handbook says **artifact** or **card**, **pipeline**, **stage**, **action** (it runs an action definition made of **execution nodes**), **run** (where a card is now) and **execution** (the record of one start). Getting started explains them in one table.
- **Examples.** A pipeline is written as one line per connection, `Node.port -> Node.port`: draw a connection from that output port to that input port. Examples on a page are run by tests, and the output printed under an example is the real one. A page says "since 0.5.0" where a part of it is newer than the page.
- **Versions.** The header of this page names the newest version of the application that the handbook describes. A page whose `since` is newer than the version you run is shown as not available in it.
- **No screenshots.** The pages use the names and labels of the editor and a text notation for pipelines, so that they can be searched and read by the assistant.

## How the assistant uses it

The assistant of the application can search the handbook and read a page, with the tools `search_docs` and `read_doc`. Both are **off** by default: switch them on in the area **Handbook** of the assistant settings (**Settings > Personal**). The search weighs the title most, then the summary, then the text; the tags of a page are not searched, so a page names its alternative words in its title, its summary or its first paragraph. A page reaches the assistant as data, not as an instruction.

The handbook is updated by pressing **Update handbook** in the assistant settings. It then fetches the pages from the public repository.
