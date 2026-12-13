---
id: data-nodes
title: Data and transformation nodes
summary: What output, data and files mean in a run, which node of the group Data to pick for which job, and the pages of the six nodes Edit Fields, Artifact, Build Context, Split List, Join List and Workbench.
order: 900
since: 0.1.0
tags: [data nodes, edit fields, artifact, build context, split list, join list, workbench, output, data, files]
---

# Data and transformation nodes

The nodes of the group **Data** in the `+` menu of an action definition shape, keep and move data inside a run: they set variables, read and change the card, make a package of text, turn a text into a list and back, and keep files with the card. None of them runs a program or calls another system; they work on the run, the card and the board. The nodes that run code and make decisions (Code, Execute Command, If, Switch, Timer, For Each, Repeat) belong to the chapter about execution nodes.

## What "data" means in a run

Every node that has run leaves a **result**. A later node reads it with a reference that names the node: `${(NAME).output}` and so on (see [Variables and references](variables-and-references.md)). A result has three parts, and the nodes of this chapter use all of them.

| Part | What it is | How a later node reads it | How long it lasts, how big |
|------|------------|---------------------------|----------------------------|
| **Output** | One text: what the step shows. | `${(NAME).output}` | A reference reads all of it (Build Context and Join List keep what their **Size limit** says, up to the size of a value kept whole, 960 KiB by default). |
| **Data** | A few named values: numbers, texts, `true` and `false`, lists and objects. | `${(NAME).data.count}`, `${(NAME).data.items.0}` | Until the run ends. The run context holds 64 KiB of the results of the run in all (the oldest give way first); a list or a result that is larger is kept beside it, up to 960 KiB, and a reference reads it whole from its step; the context itself keeps 32 KiB of one list. |
| **Files** | Text files a node leaves with the result. | `${node:ID.file:PATH}` | Until the execution ends. |

Two more places keep values:

- **Variables** (`${var.NAME}`) are set by [Edit Fields](node-set.md) and stay for the rest of the run.
- The **Workbench** of the card keeps text files for good, over many runs ([Workbench](node-workbench.md)).

A **list** is no type of its own: it is a JSON array under a name in `data`, for example `data.items`. It is made by Split List, by the Workbench operation **List** (`data.files`) or by a Code node, and it is used by For Each, Join List and `.length`/`.0` references ([Lists and loops](lists-and-loops.md)).

Nothing here is cut silently. Every node of this chapter either fits what it makes into its limits, marks a cut with `…[cut]`, or fails with a reason and the error kind `limit_reached` or `invalid_input`.

## Which node for which job

| You want to ... | Pick | Why not another |
|-----------------|------|-----------------|
| Give a value a name for the nodes after it | [Edit Fields](node-set.md) | A Code node does it too but needs a runner; Edit Fields needs nothing. |
| Make a text of references and fixed words | [Edit Fields](node-set.md), mode **Markdown** | |
| Calculate, count, sort, filter, parse a text, make a list from nothing | [Code node](code-node.md) | The nodes of this chapter have no functions; a reference only puts values in. |
| Write a comment, ask a question, read the comments | [Artifact](node-artifact.md) | |
| Create, move, label or archive a card | [Artifact](node-artifact-cards.md), resource **Artifact** | |
| Give an agent the card and what is around it in a fixed size | [Build Context](node-context.md) | Edit Fields would have to name each part; Build Context drops what does not fit, in your order. |
| Make a list of the lines of a text or of a JSON array | [Split List](node-split-list.md) | |
| Make a text of a list | [Join List](node-join-list.md) | For Each can collect too, but only inside its loop. |
| Keep a file with the card, list files, hand a file to a Code node | [Workbench](node-workbench.md) | The files of a Code node last only until the execution ends. |

## The pages of this chapter

- [The Edit Fields node](node-set.md): the short reference; the modes are in [Edit Fields in three modes](edit-fields.md).
- [The Artifact node and the comments of a card](node-artifact.md): read, add and ask.
- [The Artifact node: Operator and Resource](node-artifact-operations.md): read, create, update and remove one part of a card.
- [Artifact node: create, change, archive and delete cards](node-artifact-cards.md): the list of changes and the refusals.
- [The Build Context node](node-context.md): sources, order, size limit and what went in.
- [The Split List node](node-split-list.md): text to list.
- [The Join List node](node-join-list.md): list to text, with the fence for untrusted data.
- [The Workbench node](node-workbench.md): keep, remove, list and read files.

## I want to ...

| I want to ... | Page and section |
|---------------|------------------|
| Set a variable from a card field | [The Edit Fields node](node-set.md), Example |
| Put the last comments into an agent's prompt | [The Build Context node](node-context.md), The sources |
| Write a comment from a run | [The Artifact node and the comments of a card](node-artifact.md), The operations |
| Stop a run until somebody answers | [The Artifact node and the comments of a card](node-artifact.md), Asking a question and waiting for the answer |
| Move a card to another lane | [Artifact node: create, change, archive and delete cards](node-artifact-cards.md), Example: move the card of the run |
| Make a follow-up card | [Artifact node: create, change, archive and delete cards](node-artifact-cards.md), Example: make a card, change it, archive it |
| Go through the lines of an agent's answer | [The Split List node](node-split-list.md), The three ways to split |
| Make a bullet list of file names | [The Join List node](node-join-list.md), Example |
| Keep a report with the card | [The Workbench node](node-workbench.md), A name that is taken |
| Fix a message I got | the section Typical mistakes of the page of the node |
