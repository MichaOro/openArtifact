---
id: expressions-errors
title: Errors of references and their cures
summary: The exact messages a node shows when a reference cannot be filled in, a path is not there, a node has not run or a name is ambiguous, with the cause and the cure of each.
order: 1460
since: 0.1.0
tags: [errors, references, messages, cures, path, variables]
---

# Errors of references and their cures

A node whose reference cannot be filled in does not start. It fails, and its **Reason** in the history of the execution names the setting, the reference and the cause. For an Edit Fields node the setting is `Field 'NAME'` (the name of the row); other nodes name their setting by its label. This page lists the messages, each with its cure. The shorter table on [Variables and references](variables-and-references.md) shows the first six; these examples were each run by a test.

Every example is the pipeline `Trigger -> Fill -> Use -> Output`, with **Fill** an Edit Fields node in the mode `JSON`:

```text example=errors
Trigger.out -> Fill.in
Fill.pass -> Use.in
Use.pass -> Output.pass
```

```text setting=errors.Fill.json
{"cfg": {"name": "Ann", "list": ["a", "b"]}}
```

## A path that is not there

```text setting=errors.Use.fields
a = ${var.cfg.nope}
```

```text expected-error=errors step=Use
Field 'a': ${var.cfg.nope}: the variable 'cfg' has no 'nope'
```

**Cause:** the key is not in the object, or the number is beyond the end of the list (`${var.cfg.list.5}` says `has no '5'`), or `length` was asked of something that is not a list. **Cure:** look at the value in the step of the node that set it; the keys are case sensitive and a list counts from 0.

The same for the data of a node reads `the data of node "Fill" has no 'zzz'`. If the key should be there but is not, look at the step: an Edit Fields node whose content does not fit even as markers (more than 100 values, or the variables are full) leaves it as the file `json.json` and sets no variable, and its note says so. A value that is only too long is no such case: `${var.NAME}` and `${node:Fill.data.NAME}` read it whole ([Edit Fields in three modes](edit-fields.md)).

## A reference that is not one of the forms

```text example=malformed
Trigger.out -> Use.in
Use.pass -> Output.pass
```

```text setting=malformed.Use.fields
a = ${var.Bad}
```

```text expected-error=malformed step=Use match
Field 'a': \$\{var\.Bad\}: malformed reference \$\{var\.Bad\}: use .*
```

**Cause:** the body starts like a reference but is not one: a capital letter in a variable name, a blank before `}`, a pipe, a path after a field that takes none (`${(Fill).output.x}`). The message goes on with the list of the forms. **Cure:** write one of the forms of [The syntax of a reference](expressions-syntax.md), or pick the entry from the list the editor offers.

## The reference table

These are filled in by the same pipeline, with the line in **Use**:

| You wrote | The step **Use** says | Cure |
|-----------|-----------------------|------|
| `${var.cfg.nope}` | `Field 'a': ${var.cfg.nope}: the variable 'cfg' has no 'nope'` | Use a key that exists. |
| `${(Fill).data.cfg.zzz}` | `Field 'a': ${(Fill).data.cfg.zzz}: the data of node "Fill" has no 'zzz'` | Use a key of the data. |
| `${(Fill).output}` when two nodes are named `Fill` | `ambiguous node name "Fill": ... rename one of them` | Rename one of them, or pick the node from the list so that its id is stored. |
| `${(Later).output}` before `Later` ran | `Field 'a': ${(Later).output}: node "Later" has not run yet` | Move the node after the one it reads. |
| `${var.nope}` | `Field 'a': ${var.nope}: variable 'nope' is not set` | Set it earlier, in a node that passed. |
| `${now.x}` | `malformed reference` | `${now}` takes no path. |

A name that two nodes share is the only case in which the message differs from the reference, because it lists the nodes: `"Dup" (set) in action "Chain" and "Dup" (set) in action "Chain"`.

## When the setting is not the problem

- **The value is cut.** A reference to `output` is the whole text. A text that ends with `[output truncated]` was cut by the node (its own output limit) or by the step beyond its limit (the size of a value kept whole, 960 Ki characters by default), or it was read from `context["nodes"]` in a Code node, which shows 4 KiB. See [Limits for data](passing-data-limits.md).
- **The text of a reference shows up as it is.** A `${...}` that does not start with one of the words (`${HOME}`, `${card/title}`) is plain text and never fails; see [The syntax of a reference](expressions-syntax.md).
- **A reference does nothing in a script.** The **Code** field is not filled in; read `context` ([The run context](expressions-context.md)).

## Related pages

[Where references work](expressions-where.md), [Writing references in the editor](expressions-editor.md), [Variables](expressions-variables.md).
