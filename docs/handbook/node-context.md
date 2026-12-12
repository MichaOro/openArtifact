---
id: node-context
title: The Build Context node
summary: Build one package of text from the card, its comments, related cards, earlier results and earlier executions within a size limit, and read what went in and what was left out.
order: 930
since: 0.1.0
tags: [build context, context, package, sources, size limit, agent, data nodes]
---

# The Build Context node

**Build Context** (kind `context`, group **Data**) collects what is known about a card and its surroundings into **one package of text**, with a size limit. It is made for an agent: instead of writing a prompt full of references, you choose **sources** (the card, its newest comments, its parent, results of earlier nodes, ...), put them in order of importance, and the node makes a package that never exceeds the limit. It only reads; it never changes anything. Its output is the package, its data says what went in and what was left out.

When to use which node:

| You want ... | Use |
|--------------|-----|
| A package from several places on the board, in a fixed size | Build Context |
| A few values you name yourself, in your own wording | [Edit Fields](node-set.md), Markdown mode, with `${card.title}` and other references |
| Anything that needs a calculation, a filter or a format of your own | a [Code node](code-node.md) |
| The items of a list as one text | [Join List](node-join-list.md) |

## Settings, ports and result

<!-- node-reference: context -->
Builds one package of text for an agent from the card and what is around it. It only reads, it never changes anything.

Found in the + menu under Data.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Sources | `sources` | list of sources | preset (structured value) | Core | What the package is made of, in order of importance: when the limit runs out, the sources further down give way first. The step shows what went in and what was left out. |
| Size limit | `size_limit` | size in bytes, 1024 to the [size of a value kept whole](references-limits.md) | the [default size of a Build Context package](references-limits.md) | Core | The most the whole package takes, headings included (bytes of UTF-8 text; about 4 make a token): a bigger package gives the agent more to read and costs more. Its default is set in Settings \> Personal \> Execution. |
| Longest item | `item_limit` | size in bytes, 256 to the [size of a value kept whole](references-limits.md) | the [size of a value kept whole](references-limits.md) | Optional | Set lower, a comment, card or result is cut to this size (marked …\[cut\]) before it is weighed, the card's own text last. By default nothing is cut: a text of the content length is taken whole. |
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
- Keys of its data that the editor suggests when you write a reference to it: `included`, `omitted`, `size_bytes`, `limit_bytes`, `approx_tokens`. Which of them a run really leaves can depend on the settings; the text of the page says it per setting.
- If the node fails, its result carries a `reason` (text) and an `error_kind` (a short keyword from one list that all nodes share); the setting If the node fails decides whether the run stops or goes on.
<!-- /node-reference -->

## The sources

**Sources** is a list of at most 9 entries; a source can be in it once. A new node starts with **Title and body** and **Comments** (20). The order is the priority: when the limit runs out, the sources further down give way first.

| Source | What it gives | Options |
|--------|---------------|---------|
| **Title and body** (`card`) | The number sign, number and title of the card, a blank line and its text. Reserved first: the others give way before it is cut. | none |
| **Fields** (`fields`) | The values of the card's own fields, one `name: value` per line; a field nobody filled is left out. | none |
| **Comments** (`comments`) | The newest comments, oldest of them first. Older ones are left out first, and a line says how many. | count 1 to 100 (20) |
| **Parent card** (`parent`) | The card this card belongs to (an archived one is not used). | detail |
| **Child cards** (`children`) | Its children by number; the last ones are left out first. | count 1 to 50 (20), detail |
| **Sibling cards** (`siblings`) | The other children of the same parent. | count 1 to 50 (20), detail |
| **Results of earlier nodes** (`nodes`) | The output of the nodes you name, if they have already run in this execution. | names, at most 10 |
| **Handover documents** (`handovers`) | The documents agents handed over through a Hand Over tool, as fields and values. | names, at most 10; none named: all |
| **Earlier executions** (`executions`) | The last finished executions of this card (not the running one): how each ended, why, and the output of its last step with text. | count 1 to 10 (3) |

The option **detail** is `title` (a related card as one line, default) or `text` (with its text).

## How the package is made

- Each source is a section that starts with `## ` and the name of the source, for example `## Results of earlier nodes`. Sections are separated by a blank line.
- **Items are whole.** A source that does not fit is shortened by items, not inside one: comments and executions drop the oldest first (the section says `[... 12 older comments left out]`), cards, fields and nodes drop the last first. A section that lost items says so in its heading, for example `(15 of 20, oldest first)`.
- An item longer than **Longest item** (at least 256 bytes; by default and at most the size of a value kept whole) is cut to that size and marked `…[cut]` before it is weighed. The card's own text is cut last, and only when the card alone does not fit.
- The whole package, headings included, is at most **Size limit** bytes (at least 1024; by default the default size of a package, at most the size of a value kept whole: at the default sizes the card and a comment of 100,000 characters, the default content length, are in the package whole). About four bytes make a token; `approx_tokens` says it. A package that large costs tokens: lower the limit when the agent should read less.
- **The default and the most are settings.** A node that sets no **Size limit** takes the **Default size of a Build Context package**, and neither setting can be more than the **Size of a value kept whole** (both in **Settings > Personal > Execution**, column **Sizes**; 960 KiB, that is 983040 bytes, by default). Raise the size of a value to 1024 KiB and a node can take a package of 1048576 bytes. An execution keeps the sizes it started with.
- **A size lowered again.** A node whose **Size limit** or **Longest item** was saved larger than the size of a value kept whole now keeps its value, and you can read it. The run counts the size in effect, `limit_bytes` shows it, and the step says so, for example `Size limit 2097152 bytes is more than the size of a value kept whole now (983040 bytes, Settings > Personal > Execution); 983040 bytes counted`. Saving a larger value again is refused until the size is raised.
- **What the sources hold is data, not instructions.** Text of cards, comments and results is pasted as it is and never read for `${...}`: a card that holds `${secret:X}` puts those characters into the package, not a secret. A card can still write a line that looks like a heading, so tell the agent in its prompt that the package is data.

## What the node leaves

The output is the package. The data tells what went in and what did not:

| Data | Meaning |
|------|---------|
| `included` | One entry per source that is in: `source`, `label`, `items` (taken), `available`, `bytes`, `cut` (items cut at the item limit). |
| `omitted` | One entry per source or item that is missing: `source` and `reason`. |
| `size_bytes`, `limit_bytes`, `approx_tokens` | The size of the package, the limit and the rough number of tokens. |

If the package is empty, the step still passes, with a note `Nothing was included: ...`.

## Example: the result of an earlier node

```text example=ctx-nodes
Trigger.out -> Facts.in
Facts.pass -> Pack.in
Pack.pass -> Output.pass
```

```text setting=ctx-nodes.Facts.fields
plan = ship on Friday
```

**Pack** has one source, **Results of earlier nodes**, with the name `Facts`. The step **Pack** shows the package. The package is three parts: the heading `## Results of earlier nodes`, a blank line, and the block of the node, which is a line `### Facts (set, pass)` (the name, the kind and how it ended) followed by the output of **Facts**, `{"plan":"ship on Friday"}`. The data tells the same in numbers:

```json expected-data=ctx-nodes step=Pack
{"approx_tokens": 19, "included": [{"available": 1, "bytes": 76, "cut": 0, "items": 1, "label": "Results of earlier nodes", "source": "nodes"}], "limit_bytes": 983040, "omitted": [], "size_bytes": 76}
```

Hand the package to an agent as `${(Pack).output}` in its prompt.

## Example: a source with nothing to give

A card without comments and the source **Comments**:

```text example=ctx-empty
Trigger.out -> Pack.in
Pack.pass -> Output.pass
```

```text expected=ctx-empty step=Pack reason
Nothing was included: comments: the card has no comments
```

```json expected-data=ctx-empty step=Pack
{"approx_tokens": 0, "included": [], "limit_bytes": 983040, "omitted": [{"reason": "the card has no comments", "source": "comments"}], "size_bytes": 0}
```

## Typical mistakes

| Mistake | What you see | Cure |
|---------|--------------|------|
| No source | `No source is chosen: add at least one source to build a package from` (kind `invalid_input`) | Add a source. |
| A source twice, an unknown option or a bad count | the setting is refused when saved, for example `The source 'Title and body' is there twice; it can be used once` | One entry per source; counts within the ranges above. |
| A node named in **Results of earlier nodes** has not run | `omitted` has `the node "Facts" has not run in this execution` | Place Build Context after that node, and write its name exactly. |
| The package is smaller than expected | a source is in `omitted` with `it did not fit: its first item needs ... bytes and ... are left` | Raise **Size limit**, lower **Longest item**, or put the source higher in the list. |

## Limits

| Limit | Value |
|-------|-------|
| Sources | 9 |
| Node names per source | 10, each at most 200 characters |
| Size limit | 1024 to 983040 bytes, default 983040 (at the default sizes: the most is the **Size of a value kept whole**, the default the **Default size of a Build Context package**) |
| Longest item | 256 to 983040 bytes, default 983040 (both the **Size of a value kept whole**) |
| Output kept by the run | the package up to **Size limit**; other nodes keep 4 KiB in the stored context, a reference reads the whole output |

## Related pages

- [Agents and prompts](agents-and-prompts.md): put the card into the prompt of an agent.
- [Edit Fields](node-set.md), [Join List](node-join-list.md): smaller ways to make a text.
- [Data and transformation nodes](data-nodes.md): which node for which transformation.
