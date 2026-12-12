---
id: node-split-list
title: The Split List node
summary: Turn a text, a JSON array or a Code node's result into a list in data.items, with the exact shape it leaves, the limits and the messages it fails with.
order: 940
since: 0.2.0
tags: [split list, list, data, items, json, lines, data nodes]
---

# The Split List node

**Split List** turns one text into a **list**: one item for each line of the text, or one item for each element of a JSON array. The list is left in the `data` of the node as `data.items`, so that [For Each](lists-and-loops.md), [Join List](node-join-list.md), a Code node or any `${...}` reference can use it. A list is not a type of its own: it is a JSON array under a name in `data`. The node only reads text; it never changes the card or the run's variables.

Use Split List when you have a text and need its parts one by one: the lines an agent answered, the JSON array an HTTP node returned, a list somebody typed. Do not use it when:

- the list already is a list. A Code node can return a list in `data` directly, and the Workbench node **List** gives `data.files`; both need no Split List (see [Lists and loops](lists-and-loops.md));
- you want to set one variable from one value: that is [Edit Fields](node-set.md);
- you want a text from a list: that is [Join List](node-join-list.md).

## Settings, ports and result

<!-- node-reference: split_list -->
Turns a text into a list of items, one item for each line or each element of a JSON array. The list is data.items; later nodes read an item as ${node:ID.data.items.0} and the number of items as ${node:ID.data.items.length}.

Found in the + menu under Data.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Text to split | `source` | text, several lines, up to the [content length](references-limits.md) | empty | Core | The text that becomes a list, usually a reference to the output of an earlier node. A JSON array (also in a code block) keeps its item types, else each non-empty line is an item; no secrets. May hold references. |
| How to split | `mode` | choice: Detect (`auto`), JSON array (`json`), Item per line (`lines`) | Detect | Optional | Detect: a JSON array if the text begins with \[ (a code block around it is removed), else one item per line. JSON array: the text must be one, items keep their types; item per line: each non-empty line, trimmed. |
| If the node fails | `on_failure` | choice: Stop the run (`fail`), Continue (`continue`), Error output (`error_output`) | Stop the run | Optional | Stop the run ends the action as failed; Continue goes on through On Pass and keeps the error as data. Error output goes on through On Fail, which shows only then. |
| Retry on fail | `retry` | retry rule | none | Optional | Tries this node again when it fails; the run does not start over. A write that is tried again (HTTP, Postgres, GitHub) can happen twice. |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.

**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Input | Input | `in` | always |
| Output | On Pass | `pass` | always |
| Output | On Fail | `fail` | only when If the node fails is Error output (`error_output`) |

**Result**

- The node leaves an output and data that later nodes can refer to.
- Keys of its data that the editor suggests when you write a reference to it: `items` (a list), `count`. Which of them a run really leaves can depend on the settings; the text of the page says it per setting.
- If the node fails, its result carries a `reason` (text) and an `error_kind` (a short keyword from one list that all nodes share); the setting If the node fails decides whether the run stops or goes on.
<!-- /node-reference -->

## Step by step

1. Add **Split List** from the `+` menu (group **Data**) and connect it after the node that makes the text.
2. In **Text to split** write the text, usually a reference such as `${(Agent).output}`. The field takes up to the content length, 100,000 characters by default.
3. Leave **How to split** on **Detect**, or choose **JSON array** or **Item per line** when you know what the text is.
4. Connect **On Pass** to the node that uses the list. Read it as `${(NAME).data.items}`, one item as `${(NAME).data.items.0}` (counting starts at 0) and the number of items as `${(NAME).data.items.length}` or `${(NAME).data.count}`.

## The three ways to split

| **How to split** | What the text must be | The items |
|------------------|-----------------------|-----------|
| **Detect** (`auto`) | Anything. One code block around the text (three backticks, with or without a language) is removed first. A text that then begins with `[` is read as JSON, everything else as lines. | As the other two ways say. |
| **JSON array** (`json`) | One JSON array. | Every element keeps its type: text, number, `true`, `false`, an object or a list. |
| **Item per line** (`lines`) | Anything. | Every line that is not empty, trimmed, as text. A number on a line stays text. |

A text that is not a list fails the node; it is never turned into a list of one item.

## What the node leaves

The step shows the text `3 items` (or `1 item`). The data is the list and its length, nothing else:

```text example=split-objects
Trigger.out -> Files.in
Files.pass -> Note.in
Note.pass -> Output.pass
```

```text setting=split-objects.Files.source
[{"path": "docs/a.md", "size": 120}, {"path": "docs/b.md", "size": 80}]
```

```text setting=split-objects.Note.text
${(Files).data.items.1.path} has ${(Files).data.items.1.size} bytes of ${(Files).data.count}
```

```text expected=split-objects step=Files
2 items
```

```json expected-data=split-objects step=Files
{"count": 2, "items": [{"path": "docs/a.md", "size": 120}, {"path": "docs/b.md", "size": 80}]}
```

```text expected=split-objects comments
docs/b.md has 80 bytes of 2
```

An item that is an object is read by a path (`.1.path`). The text of the item is never searched for `${...}` again: an item that holds `${var.x}` stays that text. The same example wired to a **Note** node (Artifact, **Add comment**) is how the last block is made.

With **Detect** a text with one name on each line gives a list of texts, and a JSON array inside a code block (as an agent often answers) works too, because the block is removed first. Empty lines are dropped:

```text example=split-lines
Trigger.out -> Names.in
Names.pass -> Output.pass
```

```text setting=split-lines.Names.source
Anna

  Ben  
Cem
```

```json expected-data=split-lines step=Names
{"count": 3, "items": ["Anna", "Ben", "Cem"]}
```

## Typical mistakes

Every message below is the reason the step shows. The error kind is `invalid_input` unless the table says otherwise.

| Mistake | Reason shown | Cure |
|---------|--------------|------|
| **Text to split** is empty | `No source is set: say which text to split` | Write the text or a reference. A reference that gives an empty text gives an empty list, not this message. |
| **JSON array** and the text is no JSON | `the text is not a JSON array (Expecting value: line 1 column 1 (char 0))` | The part in brackets is the parser's own and names the place. Fix the text or choose **Item per line**. |
| **JSON array** and the text is an object | `the text is an object, not a JSON array` | Put the object into an array, or pick the array out with an earlier node. |
| An item is `null` | `item 2 is null; an item is text, a number, true, false, an object or a list` | Remove it; a list has no empty places. |
| More items than the limit | `The list has 201 items; the limit is 200 (Settings > Personal > Execution)`, kind `limit_reached` | Make the text shorter, or ask the operator to raise **Items per list**. |
| A reference cannot be filled in | `Field 'source': ${var.x}: variable 'x' is not set` | See [Variables and references](variables-and-references.md). |

## Limits

| Limit | Value |
|-------|-------|
| Items in a list | 200 by default; the operator sets 1 to 1000 (*Settings > Personal > Execution*, **Items per list**) |
| One item | 960 KiB as compact JSON (the default size of a value kept whole; a text of the content length is whole) |
| The whole list | 960 KiB as compact JSON; more fails with `limit_reached`. The run context holds only 32 KiB of the list; a reference reads the whole list from the step |
| Nesting of an item | 3 levels of objects or lists; deeper fails with `item 1 is nested deeper than 3 levels` (the number is the position of the item) |
| Text to split | 100,000 characters |

Nothing is cut silently: a limit that is reached fails the node.

## Related pages

- [Lists and loops](lists-and-loops.md): For Each and Repeat over a list, and the limits of loops.
- [Join List](node-join-list.md): the way back from a list to a text.
- [Data and transformation nodes](data-nodes.md): which node for which transformation.
- [Variables and references](variables-and-references.md): `${(NAME).data.items}` and its siblings.
