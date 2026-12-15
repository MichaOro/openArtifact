---
id: expressions-syntax
title: The syntax of a reference
summary: Every form of a ${...} reference, how a path reads into JSON and into a list, how a value is turned into text, what is not part of the syntax (defaults, filters, calculations) and how to write the characters ${ as plain text.
order: 1410
since: 0.1.0
tags: [references, syntax, path, json, list, length, node, var, card, literal, escape]
---

# The syntax of a reference

A **reference** is a piece of text of the form `${...}` in the setting of a node. Just before the node runs, the application replaces it by the value it stands for. [Variables and references](variables-and-references.md) lists the kinds in one table; this page is the full grammar: what is allowed between the braces, how a path is read, how the value becomes text and what is deliberately not there.

## The shape

A reference is `${`, a **body** and `}`. The body starts with one of these words, in lowercase, and the application decides by that word what the reference is:

| The body starts with | What follows | Example |
|----------------------|--------------|---------|
| `card.` | The name of a field of the card. | `${card.title}` |
| `var.` | The name of a variable, then an optional path. | `${var.user.name}` |
| `input.` | The name of an input of the action that runs. | `${input.who}` |
| `loop.` | `item`, `index`, `count`, `round` or `max_rounds`; after `item` a path. | `${loop.item.name}` |
| `now` | Nothing, or `:` and a time format (below). | `${now}`, `${now:date}` |
| `(` | The name of a node in parentheses, a dot, a field, an optional path. | `${(Fill).data.user.name}` |
| `node:` | The name (or the id) of a node, a dot, a field, an optional path. | `${node:Fill.data.user.name}` |
| `node.` | The older spelling: the node's name with every character other than letters, digits, `_` and `-` replaced by `_`. | `${node.Fill.output}` |
| `secret:` | The name of a stored secret, in capitals. Only where a setting allows it. | `${secret:API_KEY}` |

The field of a node is one of `output`, `exit_code`, `outcome`, `reason`, `success`, `attempts`, `duration_ms`, `error_kind`, `data` or `file:PATH`. [Variables and references](variables-and-references.md) says what each of them holds.

The form `${node:Fill.output}` is the one the editor inserts and shows. It names the node as the card shows it, and the application stores the node's id in its place when you save, so that a later rename of the node changes nothing (since 0.6.0; the stored id form `${node:ID.output}` works since 0.1.0). The form with parentheses and the form `${node.NAME...}` are older ways to write the same thing and still work. A node name that has `(`, `)` or `}` in it cannot be written in the parenthesis form; pick the node from the list the editor offers instead ([Writing references in the editor](expressions-editor.md)).

## The time and its format

`${now}` is the time of the moment, UTC, ISO 8601 to the second, with a `Z` (`2026-12-15T09:15:00Z`). `${now:date}` is the date alone (`2026-12-15`). `${now:PATTERN}` shows the time as the pattern says, always UTC: the pattern is any text, and these codes in it are replaced.

| Code | Shows | Example |
|------|-------|---------|
| `%Y` | The year, four digits. | `2026` |
| `%m` | The month, two digits. | `12` |
| `%d` | The day, two digits. | `15` |
| `%H` | The hour, 00 to 23. | `09` |
| `%M` | The minute, two digits. Not `%m`, which is the month. | `05` |
| `%S` | The second, two digits. | `07` |
| `%f` | The microseconds, six digits. | `012345` |
| `%L` | The milliseconds, three digits. | `012` |
| `%%` | A percent sign. | `%` |

`${now:%Y%m%d_%H%M%S}` gives `20261215_090507`. Any other code, such as `%h` or `%ms`, is an error that names it and lists these; the check before publishing finds it, and a run fails with the same words. A pattern may hold any character except `}`, a colon included. A file name of the Workbench node may not, but that node replaces each character that is not allowed by `_` and tells you in the step ([Workbench node](node-workbench.md)).

Several references can stand side by side in one text, such as `${now:date}_${card.title}.md`.

## Paths into JSON and into lists

A path is a row of keys separated by dots. It reads into `data` of a node, into a variable that holds an object or a list, and into `loop.item`. It does not work after `output`, `success` and the other fields of a node, nor after `card.` or `input.`.

| Path part | Reads | Example |
|-----------|-------|---------|
| a key | A key of an object. | `${var.user.name}` |
| a number | An item of a list. The first item is `0`. | `${var.user.roles.1}` |
| `length` | The number of items of a list. | `${var.user.roles.length}` |

A path is at most 8 parts deep, and a part may hold letters, digits, `_` and `-` up to 64 characters. If an object has a key named `length`, the key wins over the count. A part that is not there fails the node and the reason names it (see [Errors and cures](expressions-errors.md)); there is no silent empty value.

Build the pipeline `Trigger -> Fill -> Use -> Output`:

```text example=forms
Trigger.out -> Fill.in
Fill.pass -> Use.in
Use.pass -> Output.pass
```

**Fill** is an Edit Fields node in the mode `JSON`:

```text setting=forms.Fill.json
{"user": {"name": "Ann", "roles": ["admin", "dev"]}, "limit": 3}
```

**Use** is an Edit Fields node in the mode `Mapping`, **Fields**:

```text setting=forms.Use.fields
by_node = ${node:Fill.data.user.name}
by_old_name = ${node.Fill.data.user.name}
by_parentheses = ${(Fill).data.user.name}
second_role = ${node:Fill.data.user.roles.1}
role_count = ${var.user.roles.length}
whole_list = ${var.user.roles}
limit = ${var.limit}
title = ${card.title}
line = Dear ${var.user.name}, you have ${var.limit} tries
```

For a card with the title `Item`, the step **Use** shows:

```text expected=forms step=Use
{"by_node":"Ann","by_old_name":"Ann","by_parentheses":"Ann","second_role":"dev","role_count":"2","whole_list":"[\"admin\",\"dev\"]","limit":"3","title":"Item","line":"Dear Ann, you have 3 tries"}
```

Three forms read the same value. A reference can stand anywhere in a text, so text and references mix freely (`line`), and a setting may hold as many references as you like.

## How a value becomes text

A reference is always replaced by **text**. A text stays as it is. A number, `true`, `false`, `null`, a list or an object becomes compact JSON: no blanks, `3`, `true`, `["admin","dev"]`. A card field or an input that has no value is the empty text, not `null`. The value that is put in is never searched for references again, so a response that contains `${var.x}` stays that text.

Everything that goes into an Edit Fields line is text first. Whether the variable it sets is a number or a text is decided by the row, not by the reference: see [Variables](expressions-variables.md).

## What is not part of the syntax

The language has no more than the table above. In particular there is no

- default value: `${var.x|default:none}` is not a reference. A reference that cannot be filled in fails the node.
- filter or function: nothing like `|upper`, `|trim` or `|first_line`, and no call.
- calculation or condition: no `+`, no `?:`. Use an **If** or **Switch** node for a choice and a Code node for a calculation ([Code node](code-node.md)).
- way to pick a part of a text: a path reads JSON, not text.

The summary line on the card of a node in the editor (for example `sh · echo hi`) is written by the application with a few filters of its own (`default`, `first_line` and so on). Those belong to the manifest of the node kind and are not available in a setting.

A body with a pipe or a blank inside is a malformed reference and fails the node:

```text example=pipe
Trigger.out -> Use.in
Use.pass -> Output.pass
```

```text setting=pipe.Use.fields
a = ${card.title|default:none}
```

```text expected-error=pipe step=Use match
Field 'a': \$\{card\.title\|default:none\}: malformed reference \$\{card\.title\|default:none\}: use .*
```

The message goes on with the list of the forms that exist.

## Text that only looks like a reference

The application only treats `${` as the start of a reference when the body starts with one of the words of the table, in lowercase and with no blank right after `${`. Everything else is plain text and the node does not fail:

```text example=plain
Trigger.out -> Use.in
Use.pass -> Output.pass
```

```text setting=plain.Use.fields
home = ${HOME}
slash = ${card/title}
spaced = ${ card.title }
capitals = ${CARD.title}
dollar = $${card.title}
```

```text expected=plain step=Use
{"home":"${HOME}","slash":"${card/title}","spaced":"${ card.title }","capitals":"${CARD.title}","dollar":"$Item"}
```

The last line shows that a `$` in front is no escape: `$${card.title}` is a dollar sign and then the reference.

### The characters of a reference as plain text

There is **no escape character**. To get a text that holds `${card.title}` written out, let a node make it, because the value of a reference is never read again. A Code node can make it:

```python example=writer app
result = {"output": "Write ${card.title} here"}
```

```text example=literal
Trigger.out -> Make.in
Make.pass -> Use.in
Use.pass -> Output.pass
```

```text setting=literal.Use.fields
text = ${node:Make.output}
```

```text expected=literal step=Use
{"text":"Write ${card.title} here"}
```

Typing the same text into a setting would put the title of the card in its place. Where a node only forwards text it received (a response, a file, an item of a list), you do not need any of this: it arrives as it is.

## Related pages

[Where references work and when they are filled in](expressions-where.md), [Variables and references](variables-and-references.md), [Writing references in the editor](expressions-editor.md).
