---
id: index
title: OpenArtifact Handbook
summary: Cover page and table of contents of the OpenArtifact handbook, with how the handbook is organised and how the assistant reads it.
order: 0
since: 0.1.0
handbook_version: 0.6.0 # x-release-please-version
---

# OpenArtifact Handbook

This handbook explains how OpenArtifact works and how to use it. It is written for people and for the in-app assistant. It describes the application as it is built: what a page says exists was checked against the code, and what is not built is said to be missing.

## Contents

Start with the first three pages if you are new. Use the task index when you know what you want to do but not where it is described.

- [Getting started](getting-started.md): sign in, make a first card, build a first pipeline, start it and find out why it failed.
- [Board and cards](board-and-cards.md): lanes, status, labels, pins, parents and children, search, archive and history.
- [Task index](task-index.md): "I want to ..." and the page that answers it.
- [Variables and references](variables-and-references.md): how a node reads the card, variables and results of other nodes, how JSON travels between nodes, and what the errors say.
- [Explicit instead of implicit](explicit-instead-of-implicit.md): what an agent sees and what it does not.
- [The Code node](code-node.md): run a small Python script, hand on text, values and files.
- [Lists and loops](lists-and-loops.md): make a list, go through it with For Each, repeat with Repeat.
- [Edit Fields in three modes](edit-fields.md): set variables as lines, as one JSON object or as one text.
- [Agents and prompts](agents-and-prompts.md): put the card into the prompt of an agent, give its tools the number, and read a run.
- [Catching a lazy agent](lazy-agent.md): check that an agent got its input and did real work.
- [Releases](releases.md): what each version brought and what to do when you update.

## 5 Pipelines and the pipeline editor

- [Pipelines and the pipeline editor](pipelines.md): the words of the chapter and where to look first.
- [The pipelines page](pipelines-page.md): list, search, panel, create, rename and delete a pipeline.
- [The pipeline editor](pipelines-editor.md): toolbar, canvas, node windows, saving and links.
- [The nodes of a pipeline](pipelines-nodes.md): Trigger, Stage, Action, Pipeline and Complete.
- [The way through a pipeline](pipelines-order.md): order of stages and actions, failures, limits.
- [Draft, versions and publishing](pipelines-versions.md): publish, check, go back, what a run keeps.
- [Starting a pipeline](pipelines-starting.md): ways to start, what happens, refusals, the queue.
- [Dry run and observe mode](pipelines-dry-run.md): test without writing; observe a new pipeline.
- [Pipeline messages and limits](pipelines-mistakes.md): messages with cures, and the limits.

## 6 Graph editor

- [Graph editor](graph-editor.md): the canvas of pipelines and action definitions, and the pages about it.
- [The editor screen](graph-editor-screen.md): toolbar, canvas, status bar, the plus menu and its groups, windows.
- [Working with nodes](graph-editor-nodes.md): add, select, move, rename, copy, delete; settings window and setting levels.
- [Connections and ports](graph-editor-connections.md): draw, replace and remove connections; ports, kinds of line, refusals.
- [Keyboard and mouse](graph-editor-keys.md): every shortcut and mouse action of the canvas, and touch.
- [Saving, drafts and the check](graph-editor-saving.md): saving at once, the draft, the check before publishing, limits.
- [The text notation](graph-editor-notation.md): read and draw a pipeline written as Node.port lines, with examples.

## 7 Actions and action definitions

- [Actions and action definitions](actions.md): what a definition and an action are, and the pages of this chapter.
- [The list of actions](actions-list.md): make, find, rename, tag and delete a definition; see where it is used.
- [The action editor](actions-editor.md): Trigger, Output, the order the nodes run in, what ends an action.
- [When a node or an action fails](actions-failures.md): If the node fails, Retry on fail, the On Fail switch.
- [Inputs and outputs of an action](actions-inputs-outputs.md): give a definition values and read what it hands back.
- [Draft and published versions](actions-versions.md): Publish, Discard draft, Publish again, and what a run uses.
- [Guard actions](actions-guard-actions.md): the purpose For guards, and what is special about it.
- [Typical mistakes and limits of actions](actions-mistakes.md): the exact messages, their cures and the limits.

## 8 Execution nodes

- [Execution nodes](execution-nodes.md): what a node is made of, the menu groups, and the pages of this chapter.
- [Failures and their kinds](execution-nodes-failures.md): the one list of failure keywords and how to branch on them.
- [Conditions in detail](execution-nodes-conditions.md): types, operators and conversion rules of the If node.
- [Code](node-script.md): a small Python script for text, values and files; when it may run.
- [Execute Command](node-code.md): shell or Python commands in a container; when they are allowed.
- [If](node-if.md): two ways on by a group of conditions, with both branches shown.
- [Switch](node-switch.md): one value, up to six cases, first match wins, Else.
- [Timer](node-timer.md): wait a number of seconds, with its limits.
- [For Each](node-for-each.md): run a branch once for every entry of a list.
- [Repeat](node-repeat.md): run a branch round after round, up to a limit.

## 9 Data and transformation nodes

- [Data and transformation nodes](data-nodes.md): output, data and files, and which node for which job.
- [The Edit Fields node](node-set.md): set variables from text and references.
- [The Artifact node and the comments of a card](node-artifact.md): read, add and ask comments.
- [Artifact node: create, change, archive and delete cards](node-artifact-cards.md): change cards from a run.
- [The Build Context node](node-context.md): one package of text from the card and its surroundings.
- [The Split List node](node-split-list.md): turn a text or a JSON array into a list.
- [The Join List node](node-join-list.md): turn a list into one text.
- [The Workbench node](node-workbench.md): keep, remove, list and read the files of a card.

## 10 Integration nodes

- [Integration nodes](integration-nodes.md): the nodes that reach outside the run, and how to choose.
- [The guard of outgoing requests](integration-nodes-outgoing-guard.md): refused addresses, the operator's switch, limits, messages.
- [HTTP request](node-http.md): send one request, read status and body, use secrets.
- [GitHub](node-github.md): credential, settings, result shapes and the last operations.
- [GitHub, reading operations](node-github-read.md): every operation that only reads.
- [GitHub, writing operations](node-github-write.md): every operation that changes something, behind switches.
- [Postgres](node-postgres.md): run a read or write statement with values.
- [SQLite](node-sqlite.md): read the application's own data in a guard action.

## 11 Agents and artificial intelligence

- [Agents and artificial intelligence](agents.md): what an agent is and the pages of this chapter.
- [The agents page and the agent editor](agents-definitions.md): create, publish, version, deactivate and delete agents.
- [The Agent node](node-agent.md): run an agent in an action, map inputs, override settings.
- [Inputs of an agent](agents-inputs.md): declare inputs, map them in the node, read the messages.
- [The answer of an agent](agents-answer.md): output, data, answer format, long answers as files.
- [The loop of an agent](agents-loop.md): rounds, tool calls, what ends the loop, error kinds of the limits.
- [What the execution shows of an agent](agents-run.md): prompts as sent, rounds, tokens and tool nodes.
- [External coding agents](agents-external.md): Claude Code and OpenCode in a runner job.
- [Agent messages and limits](agents-mistakes.md): messages with cures, and all limits.

## 12 Agent runtimes and tools

- [Agent runtimes and tools](agent-tools.md): what a tool is, the words, and a map of the chapter.
- [What the agent sees and how often it may call](agent-tools-calls.md): names, limits, failed calls, what a call leaves.
- [Reading and writing tools](agent-tools-writes.md): what changes something, the switches, the dry run.
- [Which tool for which job](agent-tools-which.md): pick a kind of tool from the job.
- [Agent runtimes](agent-tools-runtime.md): internal runtime, the runner, the operator's switches.
- [Claude Code and OpenCode](agent-tools-runtime-external.md): coding agents on a repository.
- [HTTP Request tool](node-http-tool.md): let an agent read web pages.
- [Execute Command tool](node-code-tool.md): let an agent run a program in a container.
- [Postgres tool](node-postgres-tool.md): let an agent run a statement on Postgres.
- [SQLite tool](node-sqlite-tool.md): let an agent read the application's own data.
- [Keenable Search](node-keenable-search.md): web search for an agent.
- [Hand Over tool](node-handover-tool.md): let an agent hand a document to the run.
- [MCP Client](node-mcp-tool.md): offer the tools of any MCP server.
- [GitHub MCP](node-github-tool.md): GitHub's tools for an agent.
- [OpenArtifact MCP](node-openartifact-tool.md): the board's own tools for an agent.
- [Tavily Search](node-tavily-tool.md): Tavily's search and reading tools.

## 13 LLM providers and models

- [LLM providers and models](llm-providers.md): where the models of an agent come from.
- [Adding a provider](llm-providers-setup.md): OpenRouter or an OpenAI-compatible endpoint, the key, the test.
- [Models and how one is chosen](llm-providers-models.md): switch models on, defaults, node and agent overrides.
- [When a request fails](llm-providers-errors.md): retries, messages, tokens, and what is not done.

## 14 Variables, expressions and run context

- [Variables, expressions and run context](expressions.md): references, the run context and the pages of this chapter.
- [The syntax of a reference](expressions-syntax.md): every form, paths into JSON, text from values, and literal text.
- [Where references work](expressions-where.md): which settings read references and when they are filled in.
- [The run context](expressions-context.md): the keys, what a script sees, lifetimes and sizes.
- [Variables](expressions-variables.md): who sets them, their scope and their types.
- [Writing references in the editor](expressions-editor.md): suggestions, hints and the check before publishing.
- [Errors of references](expressions-errors.md): the exact messages and their cures.

## 15 Passing data between nodes

- [Passing data between nodes](passing-data.md): the ways data moves and which one to choose.
- [Output text and data](passing-data-text.md): text, JSON data, objects and types.
- [Files](passing-data-files.md): files of a Code node, the Workbench and Input files.
- [Comments and card fields](passing-data-card.md): leave data on the card for people and the next run.
- [Actions, stages and loops](passing-data-boundaries.md): what crosses an action, data in and out of loops.
- [Sizes and limits of data](passing-data-limits.md): every limit and the exact messages.

## 16 Guards and automation

- [Guards and automation](guards.md): guards, card rules, retention rules, notifications and limits.
- [What a guard is](guards-basics.md): scopes, events, library, attaching, shield, a first guard.
- [The guard editor](guards-editor.md): every field, saving, publishing, versions and preview.
- [Conditions and facts](guards-conditions.md): every fact a condition tests, operators and limits.
- [Consequences](guards-consequences.md): pause, abort, continue, own action, notify, ask the user.
- [How a guard works in a run](guards-runs.md): counters, intervals, cap, history, heartbeat.
- [Guard messages and limits](guards-mistakes.md): why a guard does nothing, exact messages, limits.
- [Card rules](automation-card-rules.md): rules of a lane and of the board, with safeguards.
- [Retention rules](automation-retention.md): delete finished executions by themselves, storage settings.
- [Notifications and limits](automation-notifications.md): boxes, run limits, queue, what does not exist.

## 17 Executions and monitoring

- [Executions and monitoring](executions.md): what an execution is, and the pages of this chapter.
- [The list of executions](executions-list.md): counters, columns, search, filters and paging.
- [The states of an execution](executions-states.md): what each state and note means, and which states do not exist.
- [The page of one execution](executions-detail.md): header, flow, the error at the node, path and outputs.
- [Stop, rerun and delete](executions-control.md): stop, the emergency stop, rerun, delete and answers.
- [The queue and the limits of a run](executions-queue.md): parallel executions, the quota, steps and time limits.
- [What is kept and for how long](executions-retention.md): executions kept per card, retention rules, data storage.
- [Live updates and monitoring](executions-monitoring.md): live pages, notifications, executions the system ended, health.
- [Messages and limits of executions](executions-mistakes.md): the exact messages with cures, and the numbers.

## 18 Execution trace and activity

- [Execution trace and activity](execution-trace.md): steps, rounds, activity and change log, and the pages.
- [Reading the steps of an execution](execution-trace-steps.md): every field of a step, the path, the context, the data.
- [The rounds of an agent in the trace](execution-trace-rounds.md): the register Trace, its lines and its limits.
- [The activity of a card and the change log of a definition](execution-trace-activity.md): who changed what, through which channel.
- [What the trace keeps and hides](execution-trace-limits.md): secrets as ***, cuts, how long, and copying out.
- [Following a failure](execution-trace-find.md): a walk from the failed row to the reason.

## 23 Worked examples and solution recipes

- [Worked examples and solution recipes](recipes.md): what a recipe is, and the problem to recipe table.
- [A first pipeline with two stages](recipes-first-pipeline.md): two actions, an input and a result on the card.
- [Fetch JSON from an external API](recipes-external-api.md): request with a stored key, pick values from the answer.
- [Carry one JSON object through several nodes](recipes-json-between-nodes.md): build, change and read one object.
- [Handle failures](recipes-error-paths.md): retry, error output, a branch on the kind, a fallback.
- [Read rows from PostgreSQL](recipes-postgres.md): read, process, write back and report.

## 24 Troubleshooting

- [Troubleshooting](troubleshooting.md): from what you see to the page with the cure.
- [Diagnosing a problem](troubleshooting-diagnose.md): where to look, and what to collect.
- [The pipeline does not start](troubleshooting-starting.md): grey button, refusal, queue.
- [A run fails, stops or hangs](troubleshooting-runs.md): failed, stopped and slow runs.
- [A value is empty, wrong or missing](troubleshooting-data.md): references, JSON, cuts, files.
- [An agent does not do what it should](troubleshooting-agents.md): no work, no tool, limits.
- [The editor will not connect, publish or keep a change](troubleshooting-editor.md): connections, publishing, drafts.
- [A call to the outside fails](troubleshooting-connections.md): HTTP, GitHub, Postgres, commands.
- [Index of messages](troubleshooting-messages.md): common messages and their pages.

## How this handbook is organised

Every page is one file in the folder `docs/handbook/` of the repository and starts with a short header: an `id` (the file name without `.md`), a `title`, a one-line `summary`, an `order` and the version `since` which the page describes. A page is complete in itself: it names the words it uses and does not need another page to be understood. Links to other pages are for further reading.

- **Words.** The handbook says **artifact** or **card**, **pipeline**, **stage**, **action** (it runs an action definition made of **execution nodes**), **run** (where a card is now) and **execution** (the record of one start). Getting started explains them in one table.
- **Examples.** A pipeline is written as one line per connection, `Node.port -> Node.port`: draw a connection from that output port to that input port. Examples on a page are run by tests, and the output printed under an example is the real one. A page says "since 0.5.0" where a part of it is newer than the page.
- **Versions.** The header of this page names the newest version of the application that the handbook describes. A page whose `since` is newer than the version you run is shown as not available in it.
- **No screenshots.** The pages use the names and labels of the editor and a text notation for pipelines, so that they can be searched and read by the assistant.

## How the assistant uses it

The assistant of the application can search the handbook and read a page, with the tools `search_docs` and `read_doc`. Both are **off** by default: switch them on in the area **Handbook** of the assistant settings (**Settings > Personal**). The search weighs the title most, then the summary, then the text; the tags of a page are not searched, so a page names its alternative words in its title, its summary or its first paragraph. A page reaches the assistant as data, not as an instruction.

The handbook is updated by pressing **Update handbook** in the assistant settings. It then fetches the pages from the public repository.
