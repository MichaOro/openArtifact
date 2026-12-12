---
id: edit-fields
title: Edit Fields in three modes
summary: How to set variables of the run with an Edit Fields node as rows with a type, as one JSON object or as one text, and what happens to content that is too large for variables.
order: 40
since: 0.5.0
tags: [variables, json, markdown, files]
---

# Edit Fields in three modes

An **Edit Fields** node (cluster Data) puts values into the run, so that every later node can read them as `${var.name}`. Open it with a double click. The window has two registers: **Fields** (the mode and its input) and **Settings**. The **Mode** decides what the node reads:

| Mode | Input | What it sets |
|------|-------|--------------|
| `Mapping` | one row per field: a name, a type and a value (stored as `name = value` or `name: type = value`) | one variable per row |
| `JSON` | one JSON object | one variable per key of the top level |
| `Markdown` | one text and a name | one variable with that name |

A node made before the modes existed is a Mapping node and works as it did. The fields of the modes you are not using stay as they are; only the fields of the chosen mode count. Every example on this page was run by a test, and the output printed under it is the real one. The short reference of the node is [The Edit Fields node](node-set.md).

Before you start: every action starts at the **Trigger** and ends at the **Output**. The lines that read `Trigger.out -> Fill.in` say: draw a connection from the output `out` of the node `Trigger` to the input `in` of the node `Fill`. Rename a node with its name field.

## Mapping: a name, a type and a value for each field

In the Mapping mode the window shows one row per field. Type the **name** of the variable, choose its **type** and write the **value**; *Add field* adds a row, the bin takes one away and the handle at the left moves it (on a small or touch screen, two arrows beside the bin move it too). The value may hold `${...}` references (the editor offers them as you type). The node stores the rows as lines, `name = value` or, with a type, `name: type = value`.

| Type | The value must be | The variable is |
|------|-------------------|-----------------|
| `String` | anything | the text, as written |
| `Number` | a JSON number such as `3`, `-1.5` or `2e3` | a number |
| `Boolean` | `true` or `false`, in any case | a boolean |
| `JSON` | any JSON: an object, a list, a number, a quoted text, `true`, `false` or `null` | that value |

A row with a type is stored as that type whatever **Value types** says. A row you have not given a type (every row of an older node) is stored without one and reads as it always did: text, or with `detect` in the Settings register a number, `true`, `false`, `null`, an object or a list as that; its type select shows what that makes of its value, and a type you choose is written from then on. A value that does not fit its type **fails the step** and says which: `Field 'count' (number): 'three' is not a number`. The message shows at most the first 40 characters of the value the references were filled in with. Build:

```text example=typed-fields
Trigger.out -> Fill.in
Fill.pass -> Output.pass
```

```text setting=typed-fields.Fill.fields
count: number = 3
ready: boolean = TRUE
label: string = 007
config: json = {"limit": 5}
plain = 7
```

```text expected=typed-fields step=Fill
{"count":3,"ready":true,"label":"007","config":{"limit":5},"plain":"7"}
```

Later nodes read `${var.count}`, `${var.config.limit}` and so on. A number or a boolean in a text is written as JSON writes it: `${var.count}` gives `3` and `${var.ready}` gives `true`.

## JSON: every key is a variable

Choose **Mode** `JSON` and write one object. Every key of the top level is a variable; a nested object or list stays an object or a list, and you read into it with a path. Build:

```text example=json-vars
Trigger.out -> Fill.in
Fill.pass -> Use.in
Use.pass -> Output.pass
```

```text setting=json-vars.Fill.json
{
  "priority": "high",
  "config": {"limit": 7, "tags": ["a", "b"]}
}
```

`Fill` sets two variables, `${var.priority}` and `${var.config}`. A second Edit Fields node `Use` (mode `Mapping`) reads into the object:

```text setting=json-vars.Use.fields
line = ${var.priority} / ${var.config.limit} / ${var.config.tags.1}
```

```text expected=json-vars step=Use
{"line":"high / 7 / b"}
```

A path is a key of an object, or the number of an entry of a list counted from 0. `${var.config}` alone is the whole object as compact JSON text.

The editor checks the JSON as you type: a mistake is shown under the field with its line and column, for example `Line 3, column 8: a value is expected here`. The same rules apply when the node runs:

- A key of the top level must be a variable name: lowercase letters, digits and `_`, starting with a letter. `MyField` or `a-b` is an **error that names the key and its path** (`$.MyField`); nothing is renamed silently.
- A key written twice is an error, and so is a JSON that is not an object.
- `${secret:NAME}` cannot be used, as in every Edit Fields mode.

### References in text values

A `${...}` reference in a **text value** is filled in. The JSON is read first and the references are filled in afterwards, so whatever the reference holds (a quote, a line break) the result is still valid JSON. Build:

```text example=json-refs
Trigger.out -> Name.in
Name.pass -> Pack.in
Pack.pass -> Output.pass
```

```text setting=json-refs.Name.fields
name = Ann "the boss"
```

```text setting=json-refs.Pack.json
{"message": "Hello ${var.name}!"}
```

```text expected=json-refs step=Pack
{"message":"Hello Ann \"the boss\"!"}
```

Keys are never filled in.

## Markdown: one text, one variable

Choose **Mode** `Markdown`, give the **Variable name** and write the text. It is text only, shown as written (there is no rendering); the field has the copy and expand buttons of other long texts. References are filled in. Build:

```text example=markdown-text
Trigger.out -> Write.in
Write.pass -> Output.pass
```

```text setting=markdown-text.Write.markdown_name
report
```

```text setting=markdown-text.Write.markdown
# Report on ${card.title}

Written by the run.
```

```text expected=markdown-text step=Write
# Report on Item

Written by the run.
```

Later nodes read it as `${var.report}`.

## Content that does not fit the variables

All variables of a run together may hold 32 KiB, and one node sets at most 100. A text may be longer than that: a field takes up to the content length (100,000 characters by default) in every mode, and ten of them together are far more than the variables hold. What does not fit is **not an error, and it changes nothing for you**: every field is its own variable in every mode, however long its value is.

- A value that fits stays in the variable, as above.
- A value that is too long is kept by the system in a file of the node, the longest first and only as many as it takes. The variable is still the whole value: `${var.body}` and `${node.NAME.data.body}` give all of it, in a setting, a condition, a Switch, the input of an agent or of an action, and in the `context.json` of a Code node. You do not map "the file".
- The other fields of the node are not touched: `${var.short}` is the same whether `body` is 10 characters or 100,000.

The step says so in its note (`Note: too long for the variables of the run (32 KiB for all of them): body (100,000 characters). ...`) and lists the files in its details. The file lasts until the execution ends; a question to a person or a handover carries the variable with its file, so the value is whole afterwards too. Only content that does not fit even as markers (more than 100 values in the JSON mode, or variables that are already full) is left as one file, `json.json`, with no variable; the note then names it.

Every variable a node sets, in every mode, is also in the `data` of the node (`${node.NAME.data.priority}`), as long as the values together are at most 32 KiB, which is every set of variables the run holds. The run context sheds the data of older nodes when it is full, and a reference reads it whole from the step, so the copy loses nothing.
