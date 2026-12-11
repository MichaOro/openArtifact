---
id: passing-data
title: Passing data between nodes
summary: The ways data moves from one node to the next (output text, data as JSON, files, comments, card fields and variables), which to use when, and the pages of this chapter on each way, the borders of an action and the limits.
order: 1500
since: 0.1.0
tags: [data, output, json, files, comments, card fields, variables, passing data]
---

# Passing data between nodes

Nodes do not call each other. A node leaves something behind and a later node reads it with a reference ([Variables, expressions and run context](expressions.md)). This chapter is about **what** a node can leave behind and which of these ways to choose. The basics, with one example of each, are on [Variables and references](variables-and-references.md).

## The ways data moves

| Way | What it is | How a later node reads it | Lasts |
|-----|-----------|----------------------------|-------|
| Output text | The text a node prints or reports, the whole text. | `${node:NAME.output}` | The execution. |
| Data | Small JSON values a node hands over: an object, a list, numbers. | `${node:NAME.data.key.0}` | The execution. |
| Variable | A value a node stores under a name. | `${var.NAME}` | The execution. |
| File | A text file a node returns, or a file in the Workbench. | `${node:NAME.file:PATH}`, **Input files** of a Code node | The execution; the Workbench file as long as the run keeps its files. |
| Comment | A comment on the card. | A Get comments node, `${node:NAME.data.comments.0.body}` | The card. |
| Card field | A field of the card you defined. | `${card.NAME}` | The card, for the next run. |

## Which to use

- **A short text or one value for the next node:** the output or a variable.
- **Structured values** (a list of names, a count, a record): `data`. It keeps its shape, and a path reads one part of it.
- **A value that several later nodes read, or that must survive a loop:** a variable.
- **Long text** (a report, a table): the output of the node, whatever its length. A file is for what must be kept as a file (the Workbench, an input file of a Code node).
- **Something a person should read:** a comment on the card.
- **Something the next run, or another card, must know:** a card field.
- **Between two actions that should not depend on each other:** the outputs and inputs of the action ([Actions and the data between them](passing-data-boundaries.md)).

## The pages of this chapter

- [Output text and data](passing-data-text.md): how text and JSON travel, strings against objects, and what a Code node sees.
- [Files](passing-data-files.md): a file out of a Code node, the Workbench, and Input files.
- [Comments and card fields](passing-data-card.md): leaving data on the card for people and for the next run.
- [Actions, stages and loops](passing-data-boundaries.md): what crosses the border of an action definition, and data into and out of loops.
- [Sizes and limits of data](passing-data-limits.md): every limit and the exact messages.

## I want to ...

| I want to ... | Page and section |
|---------------|------------------|
| Hand a list from one node to the next | [Output text and data](passing-data-text.md), section "Data" |
| Turn JSON text back into an object | [Output text and data](passing-data-text.md), section "Text and objects" |
| Hand a long text on | [Files](passing-data-files.md) |
| Keep a file for several nodes | [Files](passing-data-files.md), section "The Workbench" |
| Leave a note on the card or read the notes | [Comments and card fields](passing-data-card.md) |
| Give the next run a value | [Comments and card fields](passing-data-card.md), section "Card fields" |
| Make two actions independent | [Actions, stages and loops](passing-data-boundaries.md) |
| Know why my text was cut | [Sizes and limits of data](passing-data-limits.md) |
