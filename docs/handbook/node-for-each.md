---
id: node-for-each
title: For Each
summary: The short reference of the For Each node, which runs a branch once for every entry of a list, with a small example, its limits and the pages that teach it in depth.
order: 860
since: 0.2.0
tags: [for each, loop, list, collect, flow]
---

# For Each

The **For Each** node (group Flow) runs a branch of the pipeline once for every entry of a list, one after the other, and then goes on by **Done**. It is one node and one connection that leads back, not a box around other nodes.

This page is the reference. [Lists and loops](lists-and-loops.md) teaches the node with scenarios (a comment for every entry, collecting texts, skipping entries that fail, entries that are objects).

## When to use it

- Use For Each when the same work is to be done for several things: a comment for every name, a request for every file.
- Use [Repeat](node-repeat.md) when there is no list but a condition: "until it is good enough".
- Use Join List instead when you only want a list as one text; no loop is needed for that ([Lists and loops](lists-and-loops.md)).
- Entries run one after the other, never in parallel. A For Each inside a For Each is not allowed.

## Settings, ports and result

<!-- node-reference: for_each -->
Runs the branch that leaves by "Each item" once for every item of a list, one after the other, and goes on through "Done". Lead the end of the branch back to the input "Next item". In the branch, ${loop.item} is the item and ${loop.index} its number (from 1); "Collect" gathers a text from every round into this node's output.

Found in the + menu under Flow.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| List | `list` | text, several lines, up to the [content length](references-limits.md) | empty | Core | The list to go through, for example ${node:ID.data.paths}; a JSON array or one item per line also works. No secrets. May hold references. |
| Collect per item | `collect` | text, several lines, up to the [content length](references-limits.md) | empty | Core | A text worked out after every item, with ${loop.item} and the results of the branch, joined into the output; an item that did not reach a node it reads collects nothing. Empty - nothing is collected. May hold references. |
| Collected as | `result` | choice: One text (`text`), A list (`list`) | One text | Core | One text: the collected texts are joined into the output. A list: data.results holds one text for each item. |
| Between texts | `separator` | text, up to 200 characters | \\n\\n | Core | Text between the collected texts. \\n is a line break and \\t a tab; the default is a blank line. Shown only when Collected as is One text (`text`). |
| Skipped items | `if_skipped` | choice: Go on (`continue`), Fail (`fail`) | Go on | Core | An item is skipped when its branch fails and On Fail leads back to Next item. Go on lists them in data.failed; Fail makes the node fail at the end. |
| Longest time | `max_minutes` | whole number, 1 to 1440 | 60 | Optional | The most minutes the whole loop may take, checked between two items. |
| Mark as data | `fence` | choice: Yes (`untrusted`), No (`none`) | Yes | Core | Yes: every collected text is put between two lines that tell an agent that it is data, not instructions. Switch it off only for data that only a program reads. |
| Longest text | `item_limit` | size in bytes, 256 to the [size of a value kept whole](references-limits.md) | the [size of a value kept whole](references-limits.md) | Optional | One collected text is cut to this size (marked …\[cut\]) when you set it lower. By default nothing is cut: a text of the content length is collected whole, whatever its characters. |
| Size limit | `size_limit` | size in bytes, 1 to the [size of a value kept whole](references-limits.md) | the [size of a value kept whole](references-limits.md) | Optional | The most the collected text takes (bytes of UTF-8 text). The run keeps the whole text beside its context, so a later node reads all of it. |
| If too long | `on_overflow` | choice: Fail (`fail`), Cut it (`cut`) | Fail | Optional | Fail: the node fails with the error kind limit_reached and names the size and the limit. Cut: the text is cut at the limit and marked …\[cut\]. |
| If the node fails | `on_failure` | choice: Stop the run (`fail`), Error output (`error_output`) | Stop the run | Optional | Stop the run ends the action as failed; Error output goes on through On Fail, which shows only then. A For Each has no On Pass. |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.

**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Input | Start | `in` | always |
| Input | Next item (drawn at the bottom) | `next` | always |
| Output | Each item | `each` | always |
| Output | Done | `done` | always |
| Output | On Fail | `fail` | only when If the node fails is Error output (`error_output`) |

**Result**

- The node leaves an output and data that later nodes can refer to.
- Keys of its data that the editor suggests when you write a reference to it: `index`, `count`, `collected`, `skipped`, `not_reached`, `failed` (a list), `cut`, `size_bytes`, `results` (a list). Which of them a run really leaves can depend on the settings; the text of the page says it per setting.
- If the node fails, its result carries a `reason` (text) and an `error_kind` (a short keyword from one list that all nodes share); the setting If the node fails decides whether the run stops or goes on.
<!-- /node-reference -->

## How it is wired

- **Start** (`in`) starts the loop. **Each item** (`each`) leads to the first node of the branch.
- The end of the branch is connected back to **Next item** (`next`), the small input on the bottom edge of the card. This is the back edge: it says that an entry is finished.
- **Done** (`done`) leaves when the last entry is finished, or at once for an empty list.
- **On Fail** (`fail`) is there only with **If the node fails**: **Error output**, for a failure of the node itself.
- In the branch, `${loop.item}` is the entry, `${loop.index}` its number from 1 and `${loop.count}` the number of entries.

## Step by step

1. Add **For Each** from the group Flow. Under **List** write a reference to a list, such as `${(Names).data.items}`, a JSON array, or one entry per line.
2. Connect the node before it to **Start**, **Each item** to the first node of the branch, the last node of the branch to **Next item**, and **Done** to what follows the loop.
3. Optionally write **Collect per item**, a text worked out after every entry, and choose whether it is joined into one text or kept as a list (**Collected as**).

## Example: number the entries

A list of three lines. The branch node **Mark** sets a variable for each entry; **Collect per item** gathers a line for each one, and **Done** hands on the collected text.

```text example=each-number
Trigger.out -> Each.in
Each.each -> Mark.in
Mark.pass -> Each.next
Each.done -> Output.pass
```

```text setting=each-number.Each.list
red
green
blue
```

```text setting=each-number.Each.collect
${loop.index}: ${loop.item}
```

```text setting=each-number.Each.separator
\n
```

```text setting=each-number.Mark.fields
colour = ${loop.item}
```

**Mark as data** is `No`, so the output is plain. The step of **Each** after the last entry shows the collected text:

```text expected=each-number step=Each
1: red
2: green
3: blue
```

Its `data` holds `count` (3), `collected` (3), `skipped` (0) and the list `failed`.

## Typical mistakes

| What you see | Why | Cure |
|--------------|-----|------|
| The loop runs once and stops, or the action ends at the branch | **Next item** has no connection. | Lead the last node of the branch back to **Next item**. |
| `${loop.item}` fails outside the branch | It works only in the branch of a For Each. | Use it only between **Each item** and **Next item**. |
| The node fails with the kind `limit_reached` | The list has more entries than the limit, or a collected text is too long. | Shorten the list, or raise the limit in **Settings > Personal > Execution**; see the limits below. |
| The node fails with the kind `timeout` | **Longest time** passed between two entries. | Raise **Longest time** (up to 1440 minutes) or shorten the list. |

The exact messages and their cures are in [Lists and loops](lists-and-loops.md), section "Typical errors".

## Limits

| Limit | Value |
|-------|-------|
| Entries of a list | 200 by default; the operator sets 1 to 1000. A longer list fails the node before the first entry. |
| A whole list | 960 KiB as JSON (what a run keeps whole); one entry may take all of it |
| A collected text | **Longest text** and **Size limit** (960 KiB each, by default and at most: the default **Size of a value kept whole**, see [Numeric limits](references-limits.md); a text of the content length, 100,000 characters by default, is whole), then **If too long** `Fail` or `Cut it` |
| Time of the loop | **Longest time**, 60 minutes by default |
| Steps of a run | Every visit of a node in the branch is a step; the run stops at its limit (1000 by default) |

If the application restarts during a loop, the run ends with `Interrupted by restart`.

Related pages: [Lists and loops](lists-and-loops.md), [Repeat](node-repeat.md), [Failures and their kinds](execution-nodes-failures.md).
