---
id: expressions-where
title: Where references work and when they are filled in
summary: Which settings of which nodes accept references and which never do, and the moment at which a reference is filled in at the start of a run, before each node, in each round of a loop and when an action ends.
order: 1420
since: 0.1.0
tags: [references, settings, timing, loops, card copy, prompts, code, now]
---

# Where references work and when they are filled in

Two questions decide whether a reference does what you want: does this setting read references at all, and at which moment does the value get fixed. This page answers both.

## Settings that read references

A setting reads references when its help in the node's window says so and the editor offers the list after you type `${`. These are all of them, by node and by the label the window shows:

| Node | Settings that read references |
|------|-------------------------------|
| Edit Fields | **Fields** (Mapping), **JSON**, **Text** (Markdown) |
| If | the two sides of every condition (**Conditions**) |
| Switch | the two sides of every condition of each of its **Rules** |
| HTTP request | **URL** (path and query only), **Headers**, **Body**; the only node that also reads `${secret:NAME}` |
| Agent | **Inputs**, **Repository**, **Base branch**, **Branch** and **Target**; the prompts only in a smaller way (see below) |
| GitHub | **Repository**, **Organization or user**, **Number**, **Release ID** and the other identifiers of GitHub objects, **File path**, **Git reference**, **Title**, **Head branch**, **Base branch**, **Branch**, **Commit**, **Tag**, **Release name**, **Comment**, **Text**, **Labels**, **File content**, **Commit message** |
| GitHub MCP | **Owner** and **Repository**, the repository the agent's tools work on |
| Postgres, SQLite | **Values** (the values of the placeholders; the query itself is never filled in) |
| Artifact | **Card number**, **Field**, **Value**, **New card**, **Changes** and **Comment** |
| Workbench | **File name** and **Content** |
| Split List, Join List | **Text to split**, **List** |
| For Each | **List** and **Collect per item** |
| Repeat | **Progress measure** |
| Code | **Input files** |
| An action in a stage | the value of each of its **Inputs** |
| Output of an action, Complete of a pipeline | the **Value** of each output |

A setting that is in none of these rows reads no references: a `${...}` in it stays those characters. Two cases matter most.

- **The code of a node.** The field **Code** of a Code node and of an Execute Command node is stored exactly as typed. A script reads the run itself through the dictionary `context` ([The run context](expressions-context.md)); a shell command reads what you hand it through files and the variables of its environment.
- **Names and choices.** The name of a node, the **Language**, the **Timeout** and every other setting that is a choice or a number are fixed by you in the editor. A number that must come from the run is read from a text setting, for example the **Progress measure** of a Repeat.

### Prompts of an agent

The **System prompt** and **User prompt** of an agent read `${card.NAME}` and `${input.NAME}` and nothing else. A `${node.NAME...}`, `${(Name)...}`, `${var...}`, `${loop...}`, `${now}` or `${secret:...}` there is refused when the prompt is saved. The message ends like this, and the reason is that a prompt must not depend on the nodes around the agent:

```text
is not allowed, a prompt takes ${input.NAME} and ${card.NAME} (a field of the card the run belongs to); for anything else declare an input and map it in the node
```

The way in for everything else is the setting **Inputs** of the agent node: one `name = value` per line, where the value reads every kind of reference, and the prompt uses `${input.name}`. [Agents and prompts](agents-and-prompts.md) works through it.

### The HTTP node and the address

In the **URL**, a reference may stand in the path and in the query, never in the scheme or the host. A value that is put into the address is percent-encoded. The message for a reference in the host is:

```text
a ${node...}, ${var...}, ${card...} or ${now} reference is allowed in the path, the query, the headers and the body, not in the scheme or the host of the address
```

### Secrets

`${secret:NAME}` is only filled in where a node's help says so: the URL path and query, the headers and the body of an HTTP request. Everywhere else a secret in a text setting is refused when you save it (`${secret:NAME} cannot be a field: a variable is plain data that later nodes and the history show` for an Edit Fields node). See [Variables and references](variables-and-references.md).

## When a reference is filled in

References are not worked out when you save a setting. They are worked out **every time a node is about to run**, from the state of the run at that moment.

| Moment | What is filled in | What it sees |
|--------|-------------------|--------------|
| The run starts | Nothing yet, but the card is read into the run. | `${card.*}` is the card as it is at this moment. |
| Before a node runs | The card is read again, then all references of the node's settings, in one go. | Everything earlier nodes left, and the card as it is now. If one reference cannot be filled in, the node does not start and fails with the reason. |
| Before an action starts | The mapping of its **Inputs**. | The run and the card as they are when the action is reached. |
| The action ends at **On Pass** | The **Value** of each output of the definition. | The run at that moment. |
| Each item of a For Each, each round of a Repeat | The settings of every node inside the branch, again. | `${loop.*}` of this item or round. |
| Before the first item of a For Each | **List** once. | The run before the loop. |
| After each item | **Collect per item**. | The finished item. |
| The end of a Repeat round | **Progress measure**. | The run after the round. |
| Every time `${now}` is read | The clock. | The time at that moment, UTC, to the second. |

Three consequences:

1. **A node cannot read what has not run.** A reference to a node that runs later fails with `node "Later" has not run yet`.
2. **The card is read again before each node.** A change to the card while the run goes on, by a person, by another run or by an Artifact node, reaches `${card.*}` of the next node that starts: it is the same text an Artifact node with the operation **Get** would read at that moment. A node that has started keeps what it read, so one node never sees two values. If the card is deleted meanwhile, the run keeps the last copy it had and goes on; a card that has grown over 2 MiB fails the run before the next node with the message of a start (nothing is cut). Build the pipeline `Trigger -> Rename -> Read -> Output`: **Rename** is an Artifact node with the operation **Update**, whose **Changes** set the title to `Renamed`; **Read** is an Edit Fields node.

```text example=card-copy
Trigger.out -> Rename.in
Rename.pass -> Read.in
Read.pass -> Output.pass
```

```text setting=card-copy.Read.fields
title = ${card.title}
```

For a card with the title `Item`, **Rename** passes and the card is called `Renamed` on the board, and **Read** sees the new title, not the one the run started with:

```text expected=card-copy step=Read
{"title":"Renamed"}
```

3. **Every item is its own evaluation.** In a branch of a For Each the same setting gives a different text for each item. Build `Trigger -> Names -> Each -> Note -> Output` with the loop wiring of [Lists and loops](lists-and-loops.md): **Names** is a Split List with the **Text to split** `["Anna", "Ben"]`, **Each** a For Each with the **List** `${node:Names.data.items}`, and **Note** an Artifact node with the operation **Add comment**:

```text example=per-item
Trigger.out -> Names.in
Names.pass -> Each.in
Each.each -> Note.in
Note.pass -> Each.next
Each.done -> Output.pass
```

```text setting=per-item.Names.source
["Anna", "Ben"]
```

```text setting=per-item.Each.list
${node:Names.data.items}
```

```text setting=per-item.Note.text
Item ${loop.index} of ${loop.count}: ${loop.item}
```

The card gets two comments:

```text expected=per-item comments
Item 1 of 2: Anna
Item 2 of 2: Ben
```

### The time

`${now}` has the form `2026-12-03T09:15:00Z` and is read anew each time, so two nodes of one run, or one node in two rounds, can see two times. It exists since 0.3.0.

```text example=clock
Trigger.out -> Stamp.in
Stamp.pass -> Output.pass
```

```text setting=clock.Stamp.fields
at = ${now}
```

```text expected=clock step=Stamp match
\{"at":"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ"\}
```

The example matches the shape, because the time itself changes with every run.

## Related pages

[The syntax of a reference](expressions-syntax.md), [The run context](expressions-context.md), [Errors and cures](expressions-errors.md).
