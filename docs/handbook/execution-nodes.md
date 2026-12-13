---
id: execution-nodes
title: Execution nodes
summary: What an execution node is made of (settings, ports, a result), how the menu groups its kinds, how a node fails, and which page describes which kind.
order: 800
since: 0.1.0
tags: [execution nodes, nodes, settings, ports, result, menu groups, core, flow]
---

# Execution nodes

An action definition is a small graph between a **Trigger** and an **Output** ([Actions and action definitions](actions.md)). The boxes between them are the **execution nodes**, or just nodes: each one does one piece of work, such as running a script, comparing two values, waiting or going through a list. This chapter describes what every node has in common and then the kinds of the groups **Core** and **Flow**, one page for each kind.

## What a node is made of

Every node has the same four parts.

| Part | What it is |
|------|------------|
| Settings | What you decide: the code of a Code node, the conditions of an If. They are written in the settings window of the node and may hold references such as `${card.title}` ([Variables and references](variables-and-references.md)). Each setting has a level (Core, Optional, Advanced) that says how prominent it is ([Working with nodes](graph-editor-nodes.md)). |
| Ports | The dots on the edge of the card. Most nodes have one input, **Input** (the loop nodes have a second one for the end of their branch). Most nodes have the outputs **On Pass** and **On Fail**; a branching node has one output for each way it can choose. The ports of a node say where the run can go on. **On Fail** is there only when the setting **If the node fails** is **Error output**. |
| Result | What the node leaves behind for later nodes: an `output` (a text), `data` (named values), sometimes files, and the facts of the step (`outcome`, `reason`, `error_kind`, `attempts`, `duration_ms`). A later node reads them as `${(Name).output}`, `${(Name).data.key}` and so on. |
| Caption | The short line under the name on the card, written by the kind from its settings, such as `30 s` for a Timer. It is for reading the canvas; it changes nothing. |

The table of settings, the ports and the result of every kind on its own page are written by a tool from the same description the editor uses, so they are exactly what you see in the editor. The text around them says what the table does not: when to use the node, how to build it, what goes wrong.

## The groups of the plus menu

The **+** menu of the editor sorts the kinds into groups ([The editor screen](graph-editor-screen.md)). The groups with execution nodes, and where each is described:

| Group | Kinds | Described in |
|-------|-------|--------------|
| Core | Execute Command, Code, HTTP request | This chapter: [Execute Command](node-code.md), [Code](node-script.md). HTTP request: [chapter 10](node-http.md). |
| Flow | If, Switch, Timer, For Each, Repeat, Wait for children | This chapter: [If](node-if.md), [Switch](node-switch.md), [Timer](node-timer.md), [For Each](node-for-each.md), [Repeat](node-repeat.md), [Wait for children](node-wait-children.md). |
| Data | Edit Fields, Artifact, Build Context, Split List, Join List, Workbench | [Chapter 9](data-nodes.md) |
| Apps and data | GitHub, Postgres, SQLite | [Chapter 10](integration-nodes.md) |
| AI | Agent | [Chapter 11](agents.md) |
| Agent tools, Agent MCP | The tools and MCP nodes that hang below an agent | [Chapter 12](agent-tools.md) |
| Structure | Stage, Pipeline (and the Guard entry) | Not execution nodes: they build pipelines, see the chapter on the [graph editor](graph-editor.md) |

The pages of chapters 9 to 12 are not part of this chapter. [Edit Fields in three modes](edit-fields.md) and [Lists and loops](lists-and-loops.md) are older guides that already describe one kind of the Data group and the loops of the Flow group in depth.

## What every node does the same way

- **It runs when the path reaches its Input.** One path is followed at a time, to its end ([The action editor](actions-editor.md)). A node that is not connected from the Trigger never runs.
- **It leaves a step.** Every node that runs is a step of the execution, with its result, its reason and its time. The history shows the steps.
- **It leaves by one output.** A node with the outputs **On Pass** and **On Fail** leaves by **On Pass** when it passed. A node that chooses (If, Switch, For Each, Repeat) leaves by the output it chose, and its other outputs stay unused. An output with no connection is a dead end: the action fails and says `"Name" failed:` with what the last node said ([Typical mistakes and limits](actions-mistakes.md)).
- **It may fail, and then one setting decides what happens.** [If the node fails](actions-failures.md) is the same on every kind; the failure kinds are in [Failures and their kinds](execution-nodes-failures.md).
- **It may be tried again.** Nodes that talk to something outside the run have **Retry on fail**.

## The pages of this chapter

- [Failures and their kinds](execution-nodes-failures.md): the one list of failure kinds, how to read them in a condition.
- [Conditions in detail](execution-nodes-conditions.md): the types and operators of the If node, one by one.
- [Execute Command](node-code.md): shell or Python commands in a container, when they are allowed.
- [Code](node-script.md): a small Python script that hands back text, values and files.
- [If](node-if.md): two ways on, by a group of conditions.
- [Switch](node-switch.md): a list of rules with named outputs and a fallback.
- [Timer](node-timer.md): wait for a number of seconds.
- [For Each](node-for-each.md): run a branch once for every entry of a list.
- [Repeat](node-repeat.md): run a branch again and again, up to a limit.
- [Wait for children](node-wait-children.md): end the run until the children of the card are done or one of them wakes it.

## I want to ...

| I want to ... | Page and section |
|---------------|------------------|
| Run a shell command or a Python program | [Execute Command](node-code.md), section "When it is allowed" |
| Calculate something or write a file from the run | [Code](node-script.md), and the guide [The Code node](code-node.md) |
| Send the run one way or another by a value | [If](node-if.md) for two ways, [Switch](node-switch.md) for many, each with its own rule |
| Compare numbers, dates, lists or objects | [Conditions in detail](execution-nodes-conditions.md) |
| Wait before the next node | [Timer](node-timer.md) |
| Do the same for every entry of a list | [For Each](node-for-each.md), then [Lists and loops](lists-and-loops.md) |
| Do something until it is good enough | [Repeat](node-repeat.md), then [Lists and loops](lists-and-loops.md) |
| Know what a failure keyword such as `timeout` means | [Failures and their kinds](execution-nodes-failures.md) |
| Go on after a failure | [When a node or an action fails](actions-failures.md) |
