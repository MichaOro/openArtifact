---
id: expressions
title: Variables, expressions and run context
summary: What a reference is and what the run context is, which pages of this chapter give the syntax, the places where references work, the context, variables, the editor's help and the errors, and where to start.
order: 1400
since: 0.1.0
tags: [references, expressions, variables, run context, syntax]
---

# Variables, expressions and run context

Nodes pass nothing to each other by themselves. A setting of a node holds text, and where that text has a `${...}` in it, the application puts a value in its place just before the node runs. This chapter is the complete description of that mechanism. If you have not read it yet, start with [Variables and references](variables-and-references.md): it explains the basics with one example of each kind, and the pages here go deeper and wider.

## The words of this chapter

| Word | What it is |
|------|-----------|
| Reference | A `${...}` in a setting. It is replaced by a value when the node is about to run. |
| Expression | The handbook uses the word for a text with references in it, such as `Dear ${var.name}`. It is only text and references: there are no calculations, filters or default values. |
| Run context | What the application keeps for one execution: the card, the variables, the results of the nodes, and the inputs and the loop where they apply. |
| Variable | A name with a value that lives as long as the execution. |
| Path | The dotted part that reads into JSON or a list: `${var.user.roles.1}`. |

## The pages of this chapter

- [The syntax of a reference](expressions-syntax.md): every form, paths, how a value becomes text, what is not there, and the characters `${` as plain text.
- [Where references work and when they are filled in](expressions-where.md): the settings that read references and the moment each is worked out.
- [The run context](expressions-context.md): the keys, what a script sees, how long each part lives, the sizes.
- [Variables](expressions-variables.md): who sets them, their scope, their types.
- [Writing references in the editor](expressions-editor.md): the list of suggestions, the hints, the check before publishing.
- [Errors of references and their cures](expressions-errors.md): the exact messages.

## I want to ...

| I want to ... | Page and section |
|---------------|------------------|
| Read a field of the card, a variable or the result of a node | [Variables and references](variables-and-references.md) |
| Read one key or one item inside JSON | [The syntax of a reference](expressions-syntax.md), section "Paths into JSON and into lists" |
| Write a default value or change a text | [The syntax of a reference](expressions-syntax.md), section "What is not part of the syntax" |
| Write the characters `${` as plain text | [The syntax of a reference](expressions-syntax.md), section "The characters of a reference as plain text" |
| Know which settings read references | [Where references work](expressions-where.md), section "Settings that read references" |
| Know why the card did not change inside a run | [Where references work](expressions-where.md), section "When a reference is filled in" |
| See everything a script can read | [The run context](expressions-context.md), section "What a script sees" |
| Keep a value for the next action | [Variables](expressions-variables.md), section "Scope" |
| Find the reference I need in the editor | [Writing references in the editor](expressions-editor.md) |
| Understand a message such as `variable 'x' is not set` | [Errors of references and their cures](expressions-errors.md) |

## The next chapter

How data moves from one node to the next, in text, JSON, files, comments and card fields, is [Passing data between nodes](passing-data.md). Each node's own page, in chapters [8](execution-nodes.md), [9](data-nodes.md) and [10](integration-nodes.md), says which of its settings read references.
