---
id: passing-data-files
title: Files
summary: How a file travels between nodes, a file a Code node returns, a file kept in the Workbench and read again under a fixed name, how a Code node opens it, and the messages when a file is not there.
order: 1520
since: 0.1.0
tags: [files, workbench, input files, hand over, code node]
---

# Files

A file carries text that is too long for the output or has a name that matters. A node **returns** a file or keeps one in the **Workbench**; a later node reads it as `${node:NAME.file:PATH}`. A reference to a file gives its whole text. Files last until the execution ends.

## Where files come from

- A **Code node** returns files in `result["files"]` ([The Code node](code-node.md), sections 3 and 4).
- An **Edit Fields** node keeps a value that is too long for the variables in a file of its own; you do not read that file, `${var.NAME}` is the whole value ([Edit Fields in three modes](edit-fields.md)).
- An **agent** that passed leaves its answer as `output.md`, to hand it over to the Workbench or to a Code node. `${node:NAME.file:output.md}` is the answer whatever its length, and so is `${node:NAME.output}`.
- The **Workbench** node keeps a file for the whole execution under a name you give.

## The Workbench

The setting **Operation** of the Workbench node has the choices `Add`, `Remove`, `List` and `Read`. **Add** keeps the text of **Content** under the **File name** (folders allowed); with **Overwrite** off a name that is taken gets `-1`, `-2` and so on. **Read** hands a file to later nodes. Only a Read hands files over: a later node cannot read a file straight from an Add. **Hand over as** gives the file a fixed name, so that a later node can read `${node:Read.file:current}` whatever the file is called.

Build `Trigger -> Keep -> Read -> Use -> Shout -> Note -> Output`:

```text example=bench
Trigger.out -> Keep.in
Keep.pass -> Read.in
Read.pass -> Use.in
Use.pass -> Shout.in
Shout.pass -> Note.in
Note.pass -> Output.pass
```

**Keep** is a Workbench node with the operation `Add` and **Overwrite** `on`:

```text setting=bench.Keep.file_name
notes/${card.number}.md
```

```text setting=bench.Keep.source
Notes for ${card.title}
```

**Read** has the operation `Read`, and **Hand over as** `current`:

```text setting=bench.Read.file_name
${node:Keep.data.path}
```

**Use** is an Edit Fields node and reads the text of the file:

```text setting=bench.Use.fields
text = ${node:Read.file:current}
```

**Shout** is a Code node. Its **Input files** copy the file to the folder `in/`, where the script opens it:

```text setting=bench.Shout.input_files
${node:Read.file:current}
```

```python example=shout app
print(open("in/current").read().upper())
```

**Note** is an Artifact node with the operation `Add comment`:

```text setting=bench.Note.text
${node:Use.data.text}: ${node:Shout.output}
```

The steps show:

```text expected=bench step=Keep
Kept notes/1.md (14 bytes)
```

```text expected=bench step=Read
Read notes/1.md (14 bytes), handed over as current
```

```text expected=bench step=Use
{"text":"Notes for Item"}
```

The card gets one comment, and the Workbench holds the file:

```text expected=bench comments
Notes for Item: NOTES FOR ITEM
```

```text expected=bench files
notes/1.md: Notes for Item
```

## Reading a file in a Code node

A script does not open files by path. The setting **Input files** of the Code node lists the files it may read, one line each (`name.txt = ${node:Writer.file:hello.txt}` gives it another name), and the script opens `in/NAME`. At most 50 input files and 2 MiB together.

## Typical mistakes

| Message | Cause and cure |
|---------|----------------|
| `node "Keep" hands over a file only with the operation Read, so there is no file to read` | (Check before publishing.) Read through a Read node. |
| `node "Writer" returned no file "hello.txt": it has none in this execution` | The node made no file of that name, or has not run. The message lists the names it did return when there are some. |
| `node "Read" returned no file "x" (it returned: ...). Hand over under a fixed name with 'Hand over as' (Workbench Read)` | Set **Hand over as** and read that name. |

## Related pages

[Sizes and limits of data](passing-data-limits.md), [Lists and loops](lists-and-loops.md) section 6 builds a loop over the files of the Workbench.
