---
id: node-set
title: The Edit Fields node
summary: Short reference of the Edit Fields node, which sets variables of the run from text and references, with what it leaves, its limits and where to read more.
order: 910
since: 0.1.0
tags: [edit fields, set, variables, data nodes]
---

# The Edit Fields node

**Edit Fields** (kind `set`) puts values into the run, so that every later node can read them as `${var.name}`. It reads only the run (the card, the variables, the results of earlier nodes) and the text of its own settings; it never changes the card and never calls anything outside. This page is the short reference. The three modes, the types, JSON values and the files for content that is too big are explained in [Edit Fields in three modes](edit-fields.md).

## When to use it, and when not

| You want to ... | Use |
|-----------------|-----|
| Name a value for later nodes: a title, a number, a text made of references | Edit Fields |
| Put a longer text or a JSON object into the run | Edit Fields, mode **Markdown** or **JSON** |
| Count, sort, filter, calculate, parse a text | [Code node](code-node.md); Edit Fields has no functions |
| Turn a text into a list, or a list into a text | [Split List](node-split-list.md), [Join List](node-join-list.md) |
| Collect the card, comments and results into one package for an agent | [Build Context](node-context.md) |
| Choose between two values | an If or Switch node (chapter Execution nodes) |

## Settings, ports and result

<!-- node-reference: set -->
Found in the + menu under Data.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Mode | `mode` | choice: Mapping (`mapping`), JSON (`json`), Markdown (`markdown`) | Mapping | Core | Mapping: one 'name = value' per line; JSON: one object, each key a variable; Markdown: one text as one variable. Only the fields of the chosen mode are used; the others stay stored. |
| Fields | `fields` | text, several lines, up to 100000 characters | empty | Core | One 'name = value' or 'name: type = value' per line (string, number, boolean, json); each sets ${var.name} and data of this node. A value may hold ${node.NAME.output}, ${var.name} or ${card.name}; no secrets. Shown only when Mode is Mapping (`mapping`). May hold references. |
| JSON | `json` | code, up to 100000 characters | empty | Core | One JSON object: each top-level key is a variable; a nested value stays one (${var.config.key}). A key is a variable name (a-z, 0-9, \_); ${...} is filled in; A value too long for the variables of the run (32 KiB for all of them) is kept in a file of this node and is still read as its variable. Shown only when Mode is JSON (`json`). May hold references. |
| Variable name | `markdown_name` | text | empty | Core | The name of the variable the text becomes (lowercase letters, digits, \_): ${var.name}. Shown only when Mode is Markdown (`markdown`). |
| Text | `markdown` | text, several lines, up to 100000 characters | empty | Core | One text (Markdown or plain), shown as written; ${...} is filled in. A text too long for the variables of the run (32 KiB for all of them) is kept in a file of this node and is still read as the variable. Shown only when Mode is Markdown (`markdown`). May hold references. |
| Value types | `value_types` | choice: `text`, `detect` | text | Core | Mapping only, for a row without a type. text: every value is stored as text. detect: a value that is a number, true, false, null, a JSON object or a JSON list is stored as that. |
| If the node fails | `on_failure` | choice: Stop the run (`fail`), Continue (`continue`), Error output (`error_output`) | Stop the run | Optional | Stop the run ends the action as failed; Continue goes on through On Pass and keeps the error as data. Error output goes on through On Fail, which shows only then. |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.

**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Input | Input | `in` | always |
| Output | On Pass | `pass` | always |
| Output | On Fail | `fail` | only when If the node fails is Error output (`error_output`) |

**Result**

- The node leaves an output and data that later nodes can refer to.
- Files it leaves under a fixed name: `json.json`, `text.md`.
- It sets run variables from the setting Fields.
- If the node fails, its result carries a `reason` (text) and an `error_kind` (a short keyword from one list that all nodes share); the setting If the node fails decides whether the run stops or goes on.
<!-- /node-reference -->

The value types and the typed rows (`name: number = 3`) exist since 0.5.0.

Only the fields of the chosen **Mode** count; the fields of the other modes stay stored. A node saved before the modes existed is a Mapping node.

## Step by step

1. Add **Edit Fields** (group **Data**) between two nodes.
2. In **Mapping** write one `name = value` or `name: type = value` per line. The name is lowercase letters, digits and `_`. The types are `string`, `number`, `boolean` and `json`.
3. Read the values in later nodes as `${var.name}`, or as `${(NAME).data.name}` of this node.

## What the node leaves

| Where | What |
|-------|------|
| **Output** | In **Mapping** and **JSON** the variables as compact JSON, in **Markdown** the text. |
| **Variables** | Every name is `${var.NAME}` for all later nodes of the run. |
| **Data** | The same values (`${(NAME).data.count}`) while they are together at most 32 KiB (every set of variables the run holds). A value too long for the variables holds a marker there and reads as the whole value. |
| **Files** | A value too long for the variables of the run is kept in a file of the node (`field_NAME.md`, `field_NAME.json`, `text.md` for the Markdown text); you never read the file, the variable `${var.NAME}` is the whole value. Only content whose markers do not fit either (more than 100 values, or the variables are full) is the file `json.json` and sets no variable. |

## Example

```text example=set-basic
Trigger.out -> Fill.in
Fill.pass -> Note.in
Note.pass -> Output.pass
```

```text setting=set-basic.Fill.fields
count: number = 3
who = ${card.title}
```

```text setting=set-basic.Note.text
${var.who} has ${var.count} items
```

The step **Fill** shows the text and the data:

```text expected=set-basic step=Fill
{"count":3,"who":"Item"}
```

```json expected-data=set-basic step=Fill
{"count": 3, "who": "Item"}
```

and the card gets the comment of the **Note** node (Artifact, **Add comment**)

```text expected=set-basic comments
Item has 3 items
```

## Typical mistakes

| Mistake | Reason shown |
|---------|--------------|
| No field is written | `No field is set` |
| A value does not fit its type | `Field 'count' (number): 'three' is not a number` |
| A reference cannot be filled in | `Field 'a': ${var.token}: variable 'token' is not set` |
| A secret in a value | the setting is refused when saved: `${secret:NAME} cannot be a field: a variable is plain data that later nodes and the history show` |

All fail the step with the error kind `invalid_input`. More messages (JSON and Markdown) are in [Edit Fields in three modes](edit-fields.md).

## Limits

- At most 100 fields in one node; the variables of a whole run together hold 32 KiB.
- The fields of the JSON and Markdown modes take up to 100,000 characters.
- A value is never searched again for `${...}`: what a reference puts in stays text.

## Related pages

- [Edit Fields in three modes](edit-fields.md)
- [Variables and references](variables-and-references.md)
- [Data and transformation nodes](data-nodes.md)
