---
id: lookup-glossary
title: Glossary
summary: The words the handbook uses, in alphabetical order, each with a short definition and the page that explains it.
order: 2570
since: 0.1.0
tags: [glossary, terms, words, definitions, lookup]
---

# Glossary

The handbook keeps to a small set of words. This page lists them in alphabetical order. Each entry has a short meaning and the page that explains the word in full. The words **artifact** and **card** are the same thing; **run** and **execution** are different things ([Getting started](../getting-started.md) has the table of the main words).

| Term | Meaning | Page |
|------|---------|------|
| Action | One step inside a stage of a pipeline. It points to an action definition and runs it. | [The nodes of a pipeline](../pipelines-nodes.md) |
| Action definition | A small graph of execution nodes between a Trigger and an Output. It is made once and used by many actions. | [Actions and action definitions](../actions.md) |
| Activity | The timeline of a card (the tab History): its comments, its executions and the changes made to it. | [The activity of a card and the change log of a definition](../execution-trace-activity.md) |
| Agent | A reusable definition of a task for a language model: prompt, inputs, model, limits and answer format. It has versions. | [Agents and artificial intelligence](../agents.md) |
| Agent node | One use of an agent in one action definition. It gives the inputs their values. | [The Agent node](../node-agent.md) |
| Answer format | The fields an agent must report; the answer is checked against them. | [The answer of an agent](../agents-answer.md) |
| API token | A secret that a program sends to use the interface. The operator sets one for the installation; further access tokens are made on the Internal tab of the credentials page. | [Getting in: tokens and checks](../api-access.md) |
| Artifact | The unit of work, shown as a card on the board. | [Board and cards](../board-and-cards.md) |
| Assistant | The chat panel of the application that can read, and with permission change, cards, pipelines, agents and guards. | [The application assistant](../assistant.md) |
| Card | An artifact on the board: title, body, lane and number. | [Board and cards](../board-and-cards.md) |
| Card rule | A "when this holds, do that" line of a lane or of the board, for example set a label or archive. | [Card rules](../automation-card-rules.md) |
| Change log | The history of changes to an action definition, a pipeline or another definition. | [The activity of a card and the change log of a definition](../execution-trace-activity.md) |
| Condition | A test over values (in an If node) or over facts (in a guard). | [Conditions in detail](../execution-nodes-conditions.md) |
| Connection | A line from an output port of a node to an input port of another. | [Connections and ports](../graph-editor-connections.md) |
| Consequence | What a guard does when it fires: pause, abort, continue, run its own action, notify or ask. | [Consequences](../guards-consequences.md) |
| Credential | A stored value that opens a door, such as a token, an API key or a database address. Nodes use it by name. | [The credentials page](../security-credentials.md) |
| Data | The JSON values a node leaves next to its output text. | [Output text and data](../passing-data-text.md) |
| Draft | The version of a pipeline, an action definition or an agent that you edit. It is saved at every change. | [Draft, versions and publishing](../pipelines-versions.md) |
| Dry run | A run that writes nothing, started to test a pipeline or an action definition. | [Dry run and observe mode](../pipelines-dry-run.md) |
| Emergency stop | A switch that aborts every running execution and starts no new one. | [Notifications and limits](../automation-notifications.md) |
| Execution | The record of one start of a card in a pipeline: state, time, who started it and its steps. | [Executions and monitoring](../executions.md) |
| Execution node | A node inside an action definition that does work, such as Edit Fields or a Code node. | [Execution nodes](../execution-nodes.md) |
| Failure kind | A fixed keyword (for example `invalid_input`) that says what sort of failure a node had. | [Failures and their kinds](../execution-nodes-failures.md) |
| File | Text with a name that a node returns or keeps and a later node reads as `${node:NAME.file:PATH}`. | [Files](../passing-data-files.md) |
| Flow | The read-only picture of one execution: the frozen pipeline with what happened at each node. | [The page of one execution](../executions-detail.md) |
| Guard | A watcher attached to a place of a pipeline or action definition. It fires when its condition holds. | [What a guard is](../guards-basics.md) |
| Guard action | An action definition that only a guard runs. | [Guard actions](../actions-guard-actions.md) |
| Handbook | These pages, which the assistant can search and read. | [The handbook as the assistant's knowledge](../assistant-handbook.md) |
| Input | A named value an action definition, a pipeline or an agent declares and reads as `${input.NAME}`. | [Inputs and outputs of an action](../actions-inputs-outputs.md) |
| Instance | One installation of OpenArtifact with its own data. | [Security and what is not done](../security-mistakes.md) |
| Lane | A column of the board that holds cards. | [Board and cards](../board-and-cards.md) |
| List | A JSON list that a node makes or reads, for example with Split List. | [Lists and loops](../lists-and-loops.md) |
| MCP | The protocol the application speaks to let a program call its tools; also the tools an agent may reach. | [The MCP server](../api-mcp.md) |
| Model | One model of a provider, named by the id the server knows. | [Models and how one is chosen](../llm-providers-models.md) |
| Node | A box on the canvas of an editor. | [Working with nodes](../graph-editor-nodes.md) |
| Observe mode | A setting that lets a new pipeline run on real cards without writing, for a number of days or runs. | [Dry run and observe mode](../pipelines-dry-run.md) |
| Operator | The person who runs the installation and sets what only the operator can set. | [Operation and administration](../operation.md) |
| Output | The text a node leaves; also the last node of an action definition and the values it hands back. | [Output text and data](../passing-data-text.md) |
| Pipeline | The path a card takes: a Trigger, stages and a Complete. | [Pipelines and the pipeline editor](../pipelines.md) |
| Port | A dot on the edge of a node where a connection starts or ends. | [Connections and ports](../graph-editor-connections.md) |
| Prompt | The text a model receives, split into a user prompt and a system prompt. | [Agents and prompts](../agents-and-prompts.md) |
| Provider | A saved connection to a model server. | [LLM providers and models](../llm-providers.md) |
| Published version | A numbered, frozen copy of a draft, made by Publish. A run uses the newest one. | [Draft, versions and publishing](../pipelines-versions.md) |
| Queue | The list of starts that wait because a limit of executions at the same time is reached. | [The queue and the limits of a run](../executions-queue.md) |
| Reference | A `${...}` in a setting that is replaced by a value just before the node runs. | [Variables and references](../variables-and-references.md) |
| Retention | The rules and limits that delete old executions and their data. | [What is kept and for how long](../executions-retention.md) |
| Retry on fail | A setting that runs a node or an action again after a failure. | [When a node or an action fails](../actions-failures.md) |
| Round | One request of an agent to its model and the tool calls that follow. | [The loop of an agent](../agents-loop.md) |
| Run | Where a card is now in its pipeline and how it goes. A card has at most one. | [Executions and monitoring](../executions.md) |
| Run context | What the application keeps for one execution: the card, variables, results of nodes, inputs and loop. | [The run context](../expressions-context.md) |
| Runner | The separate service that starts a container for each job of code or coding agent. | [Agent runtimes](../agent-tools-runtime.md) |
| Runtime | Where an agent runs: the internal runtime of OpenArtifact or a coding-agent program such as Claude Code. | [Agent runtimes](../agent-tools-runtime.md) |
| Secret | The stored value of a credential, used in a setting as `${secret:NAME}` where it is allowed. | [Secrets in references](../security-secret-references.md) |
| Stage | A step of a pipeline and a frame that holds actions. | [The nodes of a pipeline](../pipelines-nodes.md) |
| State | The status of an execution: `queued`, `waiting`, `running`, `done`, `failed` or `stopped`. | [The states of an execution](../executions-states.md) |
| Step | One node that the engine ran in an execution, with its outcome, output and reason. | [Reading the steps of an execution](../execution-trace-steps.md) |
| Tool | A node attached to the Tools port of an Agent node that the model may call. | [Agent runtimes and tools](../agent-tools.md) |
| Trigger | The fixed first node of a pipeline and of an action definition. It is where the path begins, not a starter. | [The nodes of a pipeline](../pipelines-nodes.md) |
| Variable | A name with a value that lives as long as the execution. | [Variables](../expressions-variables.md) |
| Version | A numbered, frozen copy of a draft. | [Draft, versions and publishing](../pipelines-versions.md) |
| Weighted quota | A limit on how many agents may run together, counted in points. | [The queue and the limits of a run](../executions-queue.md) |
| Workbench | The files that nodes keep for the whole execution of a card. | [The Workbench node](../node-workbench.md) |

## Related pages

[Index of node kinds](lookup-node-index.md), [Index of features](lookup-feature-index.md), [Search words](lookup-search-words.md), [Getting started](../getting-started.md).
