---
id: task-index
title: Task index
summary: Look up what you want to do in OpenArtifact (sign in, make a card, run a pipeline, pass a value or JSON between nodes, loop over a list, write a prompt) and find the page that answers it.
order: 6
since: 0.1.0
tags: [index, how do I, lookup]
---

# Task index

Find what you want to do in the left column; the right column names the page and the section that answers it. A row exists only for a page that is in the handbook, so a missing row means the handbook does not cover it yet.

## Start and the board

| I want to ... | Page and section |
|---------------|------------------|
| Sign in, or find out why there is no sign-in page | [Getting started](getting-started.md), section "Sign in" |
| Make my first card | [Getting started](getting-started.md), section "Make a first card" |
| Build my first pipeline and run it | [Getting started](getting-started.md), sections "Make a first action", "Make a first pipeline" and "Start the pipeline on the card" |
| Find out why a run failed | [Getting started](getting-started.md), section "When it does not work"; the messages of references are in [Variables and references](variables-and-references.md), section "Errors and what they say" |
| Understand the words artifact, pipeline, stage, action, run and execution | [Getting started](getting-started.md), section "The words you meet" |
| Add, rename, reorder or delete a lane | [Board and cards](board-and-cards.md), section "Lanes" |
| Give a card a status or a label | [Board and cards](board-and-cards.md), sections "Status" and "Labels" |
| Keep a card at the top of its lane | [Board and cards](board-and-cards.md), section "Pin" |
| Make a card part of another card, or see how far its children are | [Board and cards](board-and-cards.md), section "Parent and children" |
| Find a card by its title or number | [Board and cards](board-and-cards.md), section "Search" |
| Take a card off the board and bring it back | [Board and cards](board-and-cards.md), section "Archive" |
| See what was done to a card and who did it | [Board and cards](board-and-cards.md), section "History" |
| Know why a card cannot be moved or deleted | [Board and cards](board-and-cards.md), section "While a run works on a card" |

## Data between nodes

| I want to ... | Page and section |
|---------------|------------------|
| Use the title, the text or a field of the card in a node | [Variables and references](variables-and-references.md), section "Card fields" |
| Pass a value from one node to a later node | [Variables and references](variables-and-references.md), sections "Variables" and "Results of earlier nodes" |
| Pass JSON from one node to another and read one value out of it | [Variables and references](variables-and-references.md), section "How JSON travels between two nodes" |
| Give an action an input and use it inside | [Variables and references](variables-and-references.md), section "Inputs of an action" |
| Use a secret, such as an API key, in an HTTP request | [Variables and references](variables-and-references.md), section "Secrets" |
| Get the current time in a node | [Variables and references](variables-and-references.md), section "Loops and the time" |
| Set variables without writing code | [Edit Fields in three modes](edit-fields.md) |
| Put a whole JSON object into variables, or one long text into one variable | [Edit Fields in three modes](edit-fields.md), sections "JSON" and "Markdown" |
| Run a small Python script, or build a text or a file | [The Code node](code-node.md) |
| Hand a file from one Code node to another | [The Code node](code-node.md), section "A file in: a second Code node" |
| Fix an error of a Code node | [The Code node](code-node.md), section "Typical errors" |

## Lists and loops

| I want to ... | Page and section |
|---------------|------------------|
| Turn a text into a list, or a list into a text | [Lists and loops](lists-and-loops.md), section "Lists" |
| Do something for every entry of a list | [Lists and loops](lists-and-loops.md), section "For Each" |
| Skip an entry that fails and go on | [Lists and loops](lists-and-loops.md), section "Scenario C: skip an entry that fails" |
| Repeat something n times, or until a condition holds, or until another round brings little | [Lists and loops](lists-and-loops.md), section "Repeat" |
| Process every file of the Workbench of a card | [Lists and loops](lists-and-loops.md), section "A worked example: process every file of the Workbench" |
| Know the limits of a loop | [Lists and loops](lists-and-loops.md), section "Limits and what they mean" |

## Agents

| I want to ... | Page and section |
|---------------|------------------|
| Tell an agent which card it works on | [Agents and prompts](agents-and-prompts.md), section "Bring the card into the prompt"; the short version is [Explicit instead of implicit](explicit-instead-of-implicit.md) |
| Give the tools of an agent the number of a card | [Agents and prompts](agents-and-prompts.md), section "Tools need the number" |
| Write a good prompt | [Agents and prompts](agents-and-prompts.md), section "Build a good prompt" |
| Choose a model, or know what a limit does | [Agents and prompts](agents-and-prompts.md), sections "Limits and cost" and "Choose the model" |
| Let one agent check the answer of another | [Agents and prompts](agents-and-prompts.md), section "An agent checks another agent" |
| Test an agent without side effects | [Agents and prompts](agents-and-prompts.md), section "Dry run and mock" |
| Know why an agent answered about the wrong card, or about nothing | [Agents and prompts](agents-and-prompts.md), section "Typical errors" |
| Stop an agent from answering "nothing found" without having looked | [Catching a lazy agent](lazy-agent.md) |

## Updates

| I want to ... | Page and section |
|---------------|------------------|
| Know what a version brought and what to do when I update | [Releases](releases.md) |

## By chapter

| I want to ... | Chapter |
|---------------|---------|
| Build, publish and start a pipeline, test it with a dry run, and understand why a start or a run was refused | [Pipelines and the pipeline editor](pipelines.md) |
| Add, move, copy and delete nodes, draw and remove connections, look up a shortcut, understand what is saved and what the check says before publishing | [Graph editor](graph-editor.md) |
| Make an action definition, build it from nodes, give it inputs and outputs, publish it and catch a failure | [Actions and action definitions](actions.md) |
| Run a command or script, send the run one way or another with If and Switch, wait, loop over a list, and read what a failure keyword means | [Execution nodes](execution-nodes.md) |
| Set variables, write comments, change or create cards, build a package for an agent, split and join lists, keep files in the Workbench | [Data and transformation nodes](data-nodes.md) |
| Call a web address, work with GitHub, run a statement on a Postgres database or read the application's own data in a guard | [Integration nodes](integration-nodes.md) |
| Make an agent and run it in an action, map its inputs, get a checked answer with fields, limit its rounds, and read what it was sent and did | [Agents and artificial intelligence](agents.md) |
| Pick a tool for an agent, keep it from changing things, understand a failed tool call or the limits of calls, and run a coding agent on a repository | [Agent runtimes and tools](agent-tools.md) |
| Connect OpenRouter or my own model server, switch models on, choose a model per agent or node, and understand a rate limit or a key error | [LLM providers and models](llm-providers.md) |
| Read a path inside JSON, find out where references work, set variables, see what a script can read and fix a reference error | [Variables, expressions and run context](expressions.md) |
| Hand text, JSON, a file, a comment or a card field to the next node, and know what crosses an action and the size limits | [Passing data between nodes](passing-data.md) |
| Pause, abort or ask on a run that loops or stalls, colour or archive cards by rule, delete old executions, and know what notifications and limits exist | [Guards and automation](guards.md) |
| Find the execution that failed, stop, rerun or delete one, understand the queue and the limits of a run, and decide what is kept | [Executions and monitoring](executions.md) |
| Read the steps of a run and the rounds of an agent, see who changed a card or a pipeline, and follow a failure to its reason | [Execution trace and activity](execution-trace.md) |
| Open the assistant, set provider and tools, let it read or change drafts, confirm a start, and read its messages | [The application assistant](assistant.md) |
| Call the integration interface with a token, create and start cards from a script, read errors, and connect an MCP client | [REST API and MCP](api.md) |
| Store a key, keep a secret out of results, sign in with the token or SSO, make a token for a program, and see what the sandbox isolates | [Credentials and security](security.md) |
| Install and start OpenArtifact, set its environment, back up and restore the data, update to a new version, read the log, and put a proxy in front | [Operation and administration](operation.md) |
| Build a first pipeline, fetch JSON, handle a failure, read PostgreSQL, answer GitHub issues, check a pull request with an agent, run several agents, guard an automatic run | [Worked examples and solution recipes](recipes.md) |
| Build a first pipeline, fetch JSON from a web service, carry one object through nodes, handle a failure with retry and a fallback, read and write PostgreSQL | [Worked examples and solution recipes](recipes.md) |
| Find out why a pipeline does not start, a run fails, a value is empty or an agent does nothing, and look up a message | [Troubleshooting](troubleshooting.md) |
| Look up a node kind, a word, a limit, a setting or a notation, or find what another tool's name is here | [Technical references and glossary](references.md) |
