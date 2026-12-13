---
id: actions
title: Actions and action definitions
summary: What an action definition is, how an action in a stage of a pipeline uses it, and which pages of this chapter explain the list, the editor, failures, inputs and outputs, versions, guard actions and typical mistakes.
order: 700
since: 0.1.0
tags: [action, action definition, trigger, output, publish, inputs, outputs]
---

# Actions and action definitions

A pipeline says where a card goes. What happens to the card on the way is done by **actions**, and what an action does is written down once, in an **action definition**. This chapter is about both: how to make a definition, what its parts are, how it hands values to a pipeline and takes them from it, and what to do when it fails.

## The words of this chapter

| Word | What it is |
|------|-----------|
| Action definition | A small graph of execution nodes between a **Trigger** and an **Output**. It has a name, an optional description and tags, and it lives on its own page, **Pipeline > Actions**. It is made once and used by many pipelines. |
| Action | One step inside a **stage** of a pipeline. It is a placeholder that points to an action definition. Its only settings are what it hands to the definition (its **Inputs**), what to do when the definition fails and whether to try again. |
| Execution node, node | One box inside a definition: Edit Fields, a Code node, an HTTP request and so on. [Execution nodes](execution-nodes.md), [Data and transformation nodes](data-nodes.md) and [Integration nodes](integration-nodes.md) describe each of them. |
| Trigger, Output | The two fixed nodes of every definition. The Trigger is where it starts, the Output is where it ends. They cannot be added twice or deleted. |
| Guard action | An action definition that is not run by a stage but by a guard. See [Guard actions](actions-guard-actions.md). |

An action with no definition behind it is an empty shell: it passes at once and does nothing. If you delete a definition, every action that used it becomes such a shell; the pipeline keeps working, but that step does nothing any more.

The same definition may be placed in many stages and in many pipelines. A change to the definition therefore reaches all of them, once it is published ([Versions](actions-versions.md)).

## The pages of this chapter

- [The list of actions](actions-list.md): make, find, rename, tag, delete and see where an action definition is used.
- [The action editor](actions-editor.md): the fixed nodes, the order in which the nodes run, On Pass and On Fail, what ends an action.
- [When a node or an action fails](actions-failures.md): If the node fails, Retry on fail, what the pipeline does with a failed action.
- [Inputs and outputs](actions-inputs-outputs.md): how a pipeline gives values to a definition and what the definition hands back.
- [Draft and published versions](actions-versions.md): Publish, Discard draft, Publish again, the check before publishing, and what a run uses.
- [Guard actions](actions-guard-actions.md): the second purpose of a definition, and what is different about it.
- [Typical mistakes and limits](actions-mistakes.md): the exact messages, their cures, and the numbers the application sets.

## I want to ...

| I want to ... | Page and section |
|---------------|------------------|
| Make a new action definition | [The list of actions](actions-list.md), section "Make an action definition" |
| Find out which pipelines use a definition before I change it | [The list of actions](actions-list.md), section "Where a definition is used" |
| Know in which order the nodes of a definition run | [The action editor](actions-editor.md), section "How the nodes run" |
| Handle a node that may fail and go on anyway | [When a node or an action fails](actions-failures.md), section "If the node fails" |
| Try a failing node again | [When a node or an action fails](actions-failures.md), section "Retry on fail" |
| Give a definition a value from the card | [Inputs and outputs](actions-inputs-outputs.md), section "Inputs" |
| Use what an action produced in the next action | [Inputs and outputs](actions-inputs-outputs.md), section "Outputs" |
| Change a definition without breaking the runs that use it | [Draft and published versions](actions-versions.md), section "What a run uses" |
| Go back to an older version | [Draft and published versions](actions-versions.md), section "Publish again" |
| Use a SQLite node | [Guard actions](actions-guard-actions.md), section "What is special about a guard action" |
| Understand an error message of an action | [Typical mistakes and limits](actions-mistakes.md) |

## What is not in the product

Two things you may look for are not there. The list has no button to copy an action definition as a whole. And a pipeline or an action cannot be imported from a JSON file in the browser; the application has no import page for them. The definitions are read and written by the editor and by the programming interface (API).

Pipelines, their stages and the pipeline editor are [chapter 5](pipelines.md). How the canvas works (moving, selecting, zooming, connecting) is [chapter 6](graph-editor.md). Each execution node has its own page in chapters [8](execution-nodes.md), [9](data-nodes.md) and [10](integration-nodes.md). Variables and references are chapters [14](expressions.md) and [15](passing-data.md); start with [Variables and references](variables-and-references.md). Guards are [chapter 16](guards.md).
