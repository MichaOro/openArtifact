---
id: variables-and-references
title: Variables and references
summary: How a node reads the card, the variables of the run, the result of an earlier node, the inputs of an action, the item of a loop and a stored secret with ${...}, how JSON travels between two nodes, and what the errors say.
order: 8
since: 0.1.0
tags: [variables, references, expressions, run context, json, card, node results, inputs, loop, secret, errors]
---

# Variables and references

A node does not read the world; it reads its settings, and a setting can hold a **reference**: `${...}`. Just before the node runs, the application replaces every reference in its settings by the value it stands for. Everything a pipeline passes from one node to another goes through references. This page lists every kind, says where each works, shows how JSON travels between two nodes and quotes the errors you will meet. Every example on it was run by a test, and the output printed under it is the real one.

The lines `Trigger.out -> Use.in` say: draw a connection from the output `out` of the node `Trigger` to the input `in` of the node `Use` (see [Getting started](getting-started.md)). The examples use **Edit Fields** nodes ([Edit Fields in three modes](edit-fields.md)) because they need no runner and no network. Type `${` in a setting and the editor offers the references that exist at that place; you do not have to remember the spellings.

## The kinds of reference

| Reference | What it is | Where it exists |
|-----------|-----------|-----------------|
| `${card.title}`, `${card.body}`, `${card.number}`, `${card.id}`, `${card.text}`, `${card.NAME}` | A field of the card the run belongs to: the built-in ones and the fields you defined. | Everywhere in the run. |
| `${var.NAME}` | A variable of the run. | After a node set it. |
| `${(Node name).field}`, `${node:ID.field}` | The result of a node that has already run. | After that node ran. |
| `${input.NAME}` | An input of the action that is running, or of the pipeline. | Inside an action that declares inputs; in a pipeline see below. |
| `${loop.item}`, `${loop.index}`, `${loop.count}`, `${loop.round}`, `${loop.max_rounds}` | The item and the round of a loop. | Inside the branch of the loop node. |
| `${now}` | The time at which the reference is filled in (since 0.3.0). | Everywhere a reference works. |
| `${secret:NAME}` | A stored secret. | Only where a node setting says so. |

The kinds of reference are exactly these. There is no expression language: no arithmetic, no conditions, no functions. For a choice between two values use an **If** or **Switch** node; for a calculation use a Code node.

## How a reference is filled in

- **Where it works.** In the settings of nodes that take text and whose help says so (Edit Fields, If, Switch, HTTP, GitHub, Artifact, Postgres, SQLite, the mapping of an action's inputs, the content of a Workbench file and more). It does not work in the **Code** field of a Code node: that text is stored as typed and a `${...}` in it stays those characters. A script reads the run itself, in the dictionary `context` (see [The Code node](code-node.md)).
- **In one pass.** The value that is put in is never searched for references again. A response that contains `${var.x}` or `${secret:X}` stays that text.
- **Text as text.** A text is put in as it is; a number, `true`, a list or an object is put in as compact JSON (`7`, `true`, `["a","b"]`). In the URL of an HTTP node the value is percent-encoded, and a reference is allowed in the path and the query but never in the scheme or the host.
- **No silent empty value.** A reference that cannot be filled in fails the node, and the reason names the reference. A card field that is defined but empty is the empty text.
- **A malformed reference stays as it is.** `${card/title}` is not a reference (the separator is a dot), so it is plain text and the node does not fail.

## Card fields: `${card.*}`

A run holds a **copy** of the card that is read again from the card **before each node**: a node sees the card as it is when it starts, the same text an Artifact node would read at that moment, whoever changed it (you, another run, an earlier node of this run). A node that has started is not changed by a later edit. The built-in fields are `id`, `number`, `title`, `body` and `text`. `${card.text}` is the number of the card with a hash sign, the title, a blank line and the body. A field that you defined is read by its **name**, which is lowercase letters, digits and `_` and at most 32 characters, not by its label. A field cannot be named like a built-in.

```text example=card-refs
Trigger.out -> Use.in
Use.pass -> Output.pass
```

```text setting=card-refs.Use.fields
title = ${card.title}
number = ${card.number}
```

For a card with the title `Write the release notes`, the step **Use** shows:

```text expected=card-refs step=Use
{"title":"Write the release notes","number":"1"}
```

A field of the card may itself hold a `${card.x}`. It is filled in too, up to 5 levels deep; a circle (`a` holds `${card.b}`, `b` holds `${card.a}`) fails the node. A card, with its title, body and fields, may hold at most 2 MiB, or the run is not started (a card you can save always runs: the limit grows with the content length).

## Variables: `${var.*}`

A variable is a name with a value that lives as long as the run. Two kinds of node set variables: **Edit Fields** (as lines, as a JSON object or as a text) and **Execute Command** (the key `vars` in its result line). Only a node that passed sets variables. A name is lowercase letters, digits and `_`, starting with a letter, up to 64 characters. All variables of a run together may hold 32 KiB and one node sets at most 100. A value is text, a number, `true`, `false`, `null`, a list or an object, nested at most 3 levels.

`${var.NAME}` is the whole value. A path reads into an object or a list: `${var.config.limit}`, `${var.tags.1}` (a list is counted from 0), and `.length` is the number of items of a list (a path into a variable is new in 0.5.0). Reading a variable that nothing has set fails the node.

## Results of earlier nodes: `${(Node name).field}`

Every node that ran leaves a result, and a later node reads it by the **name of the node as the editor shows it**, in parentheses: `${(Fill).output}`. The name may hold blanks and punctuation; only `(`, `)` and `}` are not possible in it. The editor inserts the form `${node:ID.field}` that names the node by its id, so a rename changes nothing and two nodes with one name are told apart.

| Field | Value |
|-------|-------|
| `output` | The text of the node. A reference reads all of it; the context a Code node reads and the register **Context** show the first 4 KiB. |
| `success` | `true` or `false`. |
| `outcome` | `pass` or `fail`. |
| `exit_code` | The exit code of a command, `null` for nodes that have none. |
| `reason` | Why the node failed or what it noted, `null` when there is nothing. |
| `attempts` | How many tries the node took. |
| `duration_ms` | How long it took, in milliseconds. |
| `error_kind` | A keyword that says why a node failed (`timeout`, `not_found` and others), the empty text on a success. |
| `data` | The values the node hands over, as compact JSON. |
| `data.key.sub.0` | One value inside the data: a key of an object, or the number of a list item counted from 0. |
| `file:PATH` | The text of one file the node returned: `${node:ID.file:report.md}`. It lasts until the execution ends. |

Only `data` takes a path. The older spelling `${node.NAME.output}` still works; `NAME` is the node's name with every character outside letters, digits, `_` and `-` replaced by `_`.

```text example=result-fields
Trigger.out -> Fill.in
Fill.pass -> Use.in
Use.pass -> Output.pass
```

```text setting=result-fields.Fill.fields
user = Ann
```

```text setting=result-fields.Use.fields
success = ${(Fill).success}
outcome = ${(Fill).outcome}
attempts = ${(Fill).attempts}
reason = ${(Fill).reason}
error_kind = ${(Fill).error_kind}
output = ${(Fill).output}
```

The step **Use** shows what each field is for a node that passed:

```text expected=result-fields step=Use
{"success":"true","outcome":"pass","attempts":"1","reason":"null","error_kind":"","output":"{\"user\":\"Ann\"}"}
```

Two nodes may not share a name when a reference reads it by name: the reference fails with `ambiguous node name`, and you rename one of the nodes or pick the node from the list the editor offers. A node that ran several times keeps its latest result. The whole run context is at most 64 KiB; when it grows, the oldest results lose their output first, then their data.

## How JSON travels between two nodes

A node hands JSON to the next one in its `data`, and the next one reads a path into it. In the JSON mode of **Edit Fields** (new in 0.5.0), every key of the top level is a variable and also a key of the node's `data` (as long as the values together are at most 8 KiB). Build:

```text example=json-travel
Trigger.out -> Fill.in
Fill.pass -> Use.in
Use.pass -> Output.pass
```

```text setting=json-travel.Fill.json
{"user": {"name": "Ann", "roles": ["admin", "dev"]}}
```

```text setting=json-travel.Use.fields
name = ${(Fill).data.user.name}
second = ${(Fill).data.user.roles.1}
count = ${(Fill).data.user.roles.length}
whole = ${(Fill).data.user}
first_via_var = ${var.user.roles.0}
```

```text expected=json-travel step=Use
{"name":"Ann","second":"dev","count":"2","whole":"{\"name\":\"Ann\",\"roles\":[\"admin\",\"dev\"]}","first_via_var":"admin"}
```

Read the lines one by one. `data.user.name` is a text. `data.user.roles.1` is the second item of a list. `roles.length` is the number of items. `data.user` alone is the whole object as compact JSON text. `${var.user.roles.0}` reads the same value through the variable. Everything that arrives in an Edit Fields line is text: a value is a number only when the node's **Value types** is `detect`.

The ways to hand JSON on, from the simplest:

1. **`data` of a node, read by a path**, as above. A Code node returns `data` in `result`; a Split List node returns the list `items` and its `count`.
2. **A variable**, set by Edit Fields, read by `${var.NAME}` anywhere later.
3. **The text of the output**, `${(Node).output}`, when the next node wants the JSON as one text, for example an HTTP body or a Code node that parses it.

An HTTP node does not store the parsed body of its response: its `data` has the status, the content type and whether the body was cut, and the body itself is its `output`.

## Inputs of an action: `${input.*}`

An action definition can declare **inputs** in the window of its **Trigger**: a name, a type, whether it is required and a default. Inside the definition a node reads one as `${input.NAME}`. The node that places the action in a pipeline shows one row per input and takes a text, a card field such as `${card.title}` or a result of an earlier node. A required input without a value fails the run, a row left empty uses the default, and a value that does not fit the type fails with the input and the value. Outside an action that declares the input, `${input.NAME}` fails.

In a **pipeline** `${input.NAME}` is an input of its Trigger. It has a value only in a dry run that was given inputs and in a pipeline that a Pipeline node calls; every other start gives none, and the reference fails. In the **Inputs** of an Action node it is still the pipeline's input, not the action's. The Mapping tab draws it as a line from the Trigger, but gives no hint about these starts.

For the action `Greet`, an input `who` (text, required) and one node `Say`:

```text example=inputs
Trigger.out -> Say.in
Say.pass -> Output.pass
```

```text setting=inputs.Say.fields
greeting = Hello ${input.who}
```

In the pipeline the row **who** of the action holds `${card.title}`. For a card with the title `Item`, the step **Say** shows:

```text expected=inputs step=Say
{"greeting":"Hello Item"}
```

## Loops and the time

`${loop.item}` is the current item of a **For Each** node, `${loop.item.name}` a key of an item that is an object, `${loop.index}` its number from 1, and `${loop.count}` the number of items. `${loop.round}` and `${loop.max_rounds}` are the round of a **Repeat** node and the most rounds it may run. They exist only inside the branch of that node. [Lists and loops](lists-and-loops.md) builds both with examples.

`${now}` is the time at which the reference is filled in: UTC, ISO 8601 to the second, with a `Z`, for example `2026-12-03T09:15:00Z`. It is read every time, so two nodes of one run, or one node in two rounds, see two times. It takes no path.

## Secrets: `${secret:NAME}`

A secret is stored once in the credential store and used by name. A reference `${secret:NAME}` works in the **URL path and query, the headers and the body of an HTTP node**, and nowhere else. A secret name is capital letters, digits and `_`. Other nodes name a secret in a setting of their own, never in a text: an Execute Command node lists secret names and gets them as environment variables, and the GitHub and Postgres nodes have a setting for the secret they use. In a setting whose help says "no secrets" (Edit Fields, the text fields of the GitHub and Artifact nodes and others) a secret reference is refused when you save it; Edit Fields says `${secret:NAME} cannot be a field: a variable is plain data that later nodes and the history show`.

Every result of a node that used a secret is searched for its value, and the value is replaced by `***`. That is a safety net, not a promise: a node that may read a secret can always leak it on purpose.

## Errors and what they say

A reference that cannot be filled in fails the node. The reason starts with the setting and the reference, then says why. These are the messages for the mistakes that are made most often; each was produced by a test.

| You wrote | The step says |
|-----------|---------------|
| `${var.token}` and nothing set `token` | `Field 'a': ${var.token}: variable 'token' is not set` |
| `${card.priority}` and the card has no such field | `Field 'a': ${card.priority}: the artifact has no field "priority" (it has: title, body, text, number, id)` |
| `${(Nope).output}` and no node is named `Nope` | `Field 'a': ${(Nope).output}: no node is named "Nope"` |
| `${(Later).output}` and `Later` runs after this node (an optional input of an action or agent takes its default instead) | `Field 'a': ${(Later).output}: node "Later" has not run yet` |
| `${loop.item}` outside a For Each | `Field 'a': ${loop.item}: there is no For Each here: ${loop.item} works only in the branch of a For Each node` |
| `${input.who}` where the action has no such input | `Field 'a': ${input.who}: there is no input 'who' here (the inputs are: none)` |

`Field 'a'` is the name of the line of an Edit Fields node; other nodes name their setting. The fix is in the message: set the variable, name the field, write the right node name, move the node, put the reference inside the loop. The first thing to check on a failed step is its **Reason**; it names the reference.
