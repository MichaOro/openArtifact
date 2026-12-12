---
id: references-formats
title: Formats and notation
summary: The text notation of pipelines, the reference syntax in one table and the JSON shapes of output, data and files in short, with the pages that explain each in full.
order: 2530
since: 0.1.0
tags: [notation, syntax, reference, json, output, data, files, format, cheat sheet]
---

# Formats and notation

This page is a short card of the three notations of the handbook. Each part says the rule in a few lines and links the page that explains it fully.

## The text notation of a pipeline

A drawing is written as one line per connection:

```text
Source.output_port -> Target.input_port
```

Both names are written as the node shows them. The port is its stored name (`pass`, `not_pass`, `fail`, `in`, `out`, `each`, `next`, `tools`, `start`, `end`), not its label. The fixed nodes are called `Trigger`, `Output` and `Complete`. The order of the lines is not the order of the run. A mistake such as `Check.Pass -> Yes.Input` names no port. The full rules and the table of ports are in [The text notation](graph-editor-notation.md) and [Connections and ports](graph-editor-connections.md).

## The syntax of a reference

A reference is `${`, a body and `}` in a setting. The body starts with one of these words:

| The body starts with | Reads | Example |
|----------------------|-------|---------|
| `card.` | A field of the card | `${card.title}` |
| `var.` | A variable, then an optional path | `${var.user.name}` |
| `input.` | An input of the action that runs | `${input.who}` |
| `loop.` | `item`, `index`, `count`, `round` or `max_rounds` | `${loop.item.name}` |
| `now` | The time the node runs (UTC) | `${now}` |
| `node:` | A node by its name, then a field and an optional path | `${node:Fill.data.user.name}` |
| `(` | The older form with the node name in parentheses | `${(Fill).output}` |
| `secret:` | A stored secret, where a setting allows it | `${secret:API_KEY}` |

The field of a node is one of `output`, `exit_code`, `outcome`, `reason`, `success`, `attempts`, `duration_ms`, `error_kind`, `data` or `file:PATH`. A path is dotted keys, numbers for list items (the first is `0`) and `length` for the count of a list; it is at most 8 parts deep. A reference that cannot be read fails the node and names the part. See [The syntax of a reference](expressions-syntax.md), [Variables and references](variables-and-references.md) and [Errors of references and their cures](expressions-errors.md).

## The JSON shapes

Every node that runs leaves its **output**, a text, and its **data**, JSON values. A **Code node** hands them on with one dictionary:

| Key | Shape | Read as |
|-----|-------|---------|
| `output` | A text | `${node:Code.output}` |
| `data` | An object, at most 1048576 characters (1 Mi) as JSON; the key `files` is reserved | `${node:Code.data.count}` |
| `files` | A list of `{"path": ..., "content": ...}` | `${node:Code.file:names.txt}` |

Only these three keys are accepted. A file is read as a reference with its path, `${node:NAME.file:PATH}`, and gives its whole text; it lasts until the execution ends. The data of a node as a whole is read as compact JSON text; a row of an Edit Fields node with the type `json` reads it again as an object. The sizes are in [Numeric limits](references-limits.md). The full pages are [The Code node](code-node.md), [Output text and data](passing-data-text.md) and [Files](passing-data-files.md).

## An example

A node **Fill** (Edit Fields, mode `JSON`) makes the object, and **Use** (Edit Fields, mode `Mapping`) reads it three ways:

```text example=formats
Trigger.out -> Fill.in
Fill.pass -> Use.in
Use.pass -> Output.pass
```

```text setting=formats.Fill.json
{"items": ["a", "b"], "count": 2}
```

```text setting=formats.Use.fields
first = ${node:Fill.data.items.0}
size = ${var.items.length}
whole = ${node:Fill.data.items}
```

The step **Use** shows:

```text expected=formats step=Use
{"first":"a","size":"2","whole":"[\"a\",\"b\"]"}
```

## Related pages

[Settings areas](references-settings.md), [Technical references and glossary](references.md), [Passing data between nodes](passing-data.md).
