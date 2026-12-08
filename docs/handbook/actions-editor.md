---
id: actions-editor
title: The action editor
summary: The two fixed nodes of an action definition (Trigger and Output), how the nodes between them run one after another, how On Pass and On Fail lead the way, and what ends an action and what its result is.
order: 720
since: 0.1.0
tags: [action editor, trigger, output, on pass, on fail, dead end, steps]
---

# The action editor

The editor draws one action definition as boxes (nodes) and lines (connections). Open it with **Open** on the page [The list of actions](actions-list.md). The toolbar has **All actions** (back to the list), a mark that says **Draft** or `v3 published` ([Versions](actions-versions.md)) and the zoom buttons. Everything you change is saved at once; there is no Save button. The mechanics of the canvas (select, move, zoom, connect) are described in chapter 6; this page is about what a definition means.

## The two fixed nodes

Every definition has a **Trigger** and an **Output**. Both are there from the start, and neither can be added again or deleted: `The trigger of a action stays`, `The output of a action stays` and `A action comes with its trigger; it cannot be added` are the messages the application gives (the grammar is the application's).

| Node | Ports | Settings |
|------|-------|----------|
| **Trigger** | One output, **Next**. | **Inputs**: what the definition takes from the pipeline. See [Inputs and outputs](actions-inputs-outputs.md). |
| **Output** | Inputs **On Pass** and, only while its switch is on, **On Fail**. | **On Fail** (a switch, off by default) and **Outputs**: what the definition hands back. |

The window of the Trigger has two tabs, **Inputs** and **Dry run**. The Dry run runs this definition by itself from its Trigger to its Output: "Everything that writes is skipped; add a test card to give it one." This chapter only notes that the tab exists.

## Add nodes

Press the `+` at the lower left of the canvas and choose a node. A definition accepts the execution nodes and the Timer (chapters [8](execution-nodes.md), [9](data-nodes.md) and [10](integration-nodes.md)). It does not accept the nodes of a pipeline: a stage, an action, a called pipeline and Complete are refused with `A action cannot contain a stage` and similar. A node that only a guard may use (SQLite) is refused in an ordinary definition, see [Guard actions](actions-guard-actions.md).

Give every node a name that says what it does (select it and press F2). A later node reads its result by that name, so two nodes with one name are a trap: see [Variables and references](variables-and-references.md).

## How the nodes run

A run goes through a definition on one path, node by node:

1. It starts at the **Trigger** and follows the connection from **Next**.
2. The node it reaches runs. A node that passed leaves by **On Pass**. A node that failed leaves by **On Fail** if you made that port available (**If the node fails**: **Error output**, see [When a node or an action fails](actions-failures.md)). Some nodes choose their own port, for example the branches of an If node.
3. The run follows the connection from that port to the next node, and so on.
4. When it arrives at the **Output**, the action ends.

Each port has one connection. Drawing a second connection from a port that already has one replaces the first. There are no parallel branches: a path is followed to its end before anything else happens. A node cannot be connected to itself (`A set cannot feed itself`), but a path may return to an earlier node through other nodes, and the loop nodes are made for that. Every node that runs counts as a **step**; one execution may take at most 1000 steps (you can change it in **Settings > Personal > Execution**, from 10 to 100000). A path that goes in a circle too long ends with `The pipeline does not come to an end: more than 1000 steps (Settings > Personal > Execution)`.

Every node that runs is recorded as a step of the execution with its output, its reason and its data, the Trigger and the Output included.

## What ends an action and what the result is

An action ends in one of two ways:

| Way | Result | What the pipeline sees |
|-----|--------|------------------------|
| The run arrives at **Output > On Pass** | The action **passed**. | The values of **Outputs**, worked out now, are the data of the action. |
| The run arrives at **Output > On Fail** | The action **failed**. | No outputs. |

The action also fails when a node fails and nothing catches it (**If the node fails** is **Stop the run**), and when a node leaves by a port that has no connection: the path is a **dead end**. A dead end is the most common mistake of a new definition. The action fails and says `"Greet" failed:` followed by what the last node said (its reason, or the last 200 characters of its output). Connect every port a node can leave by, or connect the node to the Output.

When the run arrives at the Output through On Pass but a value of **Outputs** cannot be worked out (a reference to a node that did not run, a text that is not a number for a number output), the action fails and the step **Output** says why: `output 'count': 'count' must be a number, not 'abc'`.

## Example: catch a failure and go on

The node **Fill** reads a variable that nothing has set, so it fails. Its **If the node fails** is **Error output**, so it leaves by **On Fail** into **Recover**, which reads the message. Both paths end at **On Pass** of the Output, so the action passes.

```text example=recover
Trigger.out -> Fill.in
Fill.pass -> Output.pass
Fill.fail -> Recover.in
Recover.pass -> Output.pass
```

```text setting=recover.Fill.fields
msg = Hello ${var.who}
```

```text setting=recover.Recover.fields
msg = Recovered: ${(Fill).data.error.message}
```

The step **Fill** failed, and it kept the message as data of its step:

```text expected-error=recover step=Fill
Field 'msg': ${var.who}: variable 'who' is not set
```

The step **Recover** shows:

```text expected=recover step=Recover
{"msg":"Recovered: Field 'msg': ${var.who}: variable 'who' is not set"}
```

If the line `Recover.pass -> Output.pass` were `Recover.pass -> Output.fail`, the action would fail after the recovery, with what **Recover** said as its reason.

Related pages: [The Mapping tab](graph-editor-mapping.md) (which node uses a value of which, and how to map one), [Actions and action definitions](actions.md), [When a node or an action fails](actions-failures.md), [Edit Fields in three modes](edit-fields.md), [Lists and loops](lists-and-loops.md).
