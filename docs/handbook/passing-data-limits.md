---
id: passing-data-limits
title: Sizes and limits of data
summary: The size limit of each way data moves between nodes (output, data, variables, files, inputs, comments, lists, text settings), what the application does when a limit is reached and the exact messages.
order: 1550
since: 0.1.0
tags: [limits, size, truncated, data, files, errors]
---

# Sizes and limits of data

Every way data moves has a limit, because the run keeps it in one piece. The application never cuts silently: it cuts with a mark, moves the content to a file, or fails with a message that names the limit.

## The limits

| What | Limit | At the limit |
|------|-------|--------------|
| Output of a node in the run | 4 KiB | The stored context and the context a Code node reads keep the first 4 KiB and end with `[output truncated]`. A reference to the output reads the whole text (the step keeps up to the size of a value kept whole, 960 Ki characters by default, cut with a mark beyond that). |
| `data` of a Code node | 1048576 characters (1 Mi) as JSON | The node fails and says so. The result line (the last line of output) is read up to 4 MiB. |
| Values of an Edit Fields node as `data` | 32 KiB (every set of variables the run holds) | Variables only; no data of the node. |
| All variables | 32 KiB | The node fails. An Edit Fields node (any mode) does not: it keeps the longest values in files of its own and every variable stays the whole value. |
| A content text (a setting, a text input, a comment, the text of a card, a text field of a card, a message of the assistant) | the content length, 100,000 characters by default, nowhere lower | The text is refused above it; what does not fit the run is kept in a file or read whole from the step, never cut. |
| The card a run starts with | 2 MiB | The run does not start (a card a user can save always runs; it is held beside the 64 KiB of the run context). |
| The inputs of one action together | 8 MiB (the operator sets it: `OPENARTIFACT_RUN_INPUTS_MAX_BYTES`) | The action does not start. |
| The run context | 64 KiB | The oldest results lose output, then data, then the entry. |
| Files of a node | 50 files, 1 MiB each, 5 MiB together | The node fails. |
| Files of an execution | 50 MiB | The node fails. |
| Input files of a Code node | 50 files, 2 MiB together | The node fails. |
| A list | 200 items, 960 KiB an entry and together | The list node fails. |
| A comment read back | 100,000 characters each, 960 KiB together (settings, the same at most) | Whole by default; a lowered setting cuts with a mark, older ones are left out; the comments stay on the card. |
| A result carried over a question or a handover | whole (a larger one by reference) | The new run reads output and data from the steps of the run that held them; only a deleted run leaves what the question carried, and a step that misses data says why. |
| A result of SQLite or Postgres | 960 KiB of rows, the first row whole | More rows are left out and `truncated` says so. |
| The body of one GitHub issue, pull request, release or other object | 100,000 characters (GitHub holds 65,536) | Whole, in a list as alone. |

The Workbench has limits of its own (50 files, 1 MiB each, 5 MiB together by default); the operator can change them in the settings of the run.

## The sizes you set

**Settings > Personal > Execution**, column **Sizes**, holds three sizes. Each field shows its range and default, and one **Save** stores them with the limits of a run.

**Content length** (100,000 to 250,000 characters, default 100,000) is the longest content text: 100,000 characters of a content text, in the table and anywhere in the handbook, is this default. It is the one number of every text the table names, of the text settings of nodes, the prompts of an agent, the inputs and outputs of an action, the fields of an answer format and the entries of a list. A change holds at once for a text you save and for the executions that start afterwards. It can only be raised above 100,000: content is never held shorter. A longer content length needs a larger **Size of a value kept whole** (one text in the widest characters must fit in it), and the form refuses a value that does not fit with a sentence that says what it needs.

**Size of a value kept whole** (960 to 2,048 KiB, default 960): 960 KiB in the table (a list and an entry of it, the comments read back, the rows of SQLite or Postgres) is this default. The same size bounds the text Join List and For Each make, the package of Build Context, the data of GitHub, the list of the Workbench, and the `data` of a Code node (that size and 64 KiB: 1048576 characters by default). The stored output of a step follows it too (that size in characters), all stored outputs of an execution (that size and 64 Ki characters, at least 1024 Ki), and a mock (its output, reason and data together: that size and 64 KiB), so a value kept whole while the run lasts is whole after it: in its step, after a restart, after a question or a handover. Raise it when a value of yours is larger; a run then holds more in memory and a step more on disk.

**Default size of a Build Context package** (1 KiB up to the size of a value kept whole, default 960 KiB) is the **Size limit** of a Build Context node that sets none of its own: a smaller package costs fewer tokens ([The Build Context node](node-context.md)).

- **An execution keeps the sizes it started with.** A change applies to the executions that start afterwards, like the other limits of a run.
- **Nothing is cut that was whole before.** A larger size only lets more through; a value over it fails with the message of its node, as before.
- **A content length lowered again** leaves what is stored as it is: a card, a comment, a prompt or a setting that is longer stays whole, is read and runs. Only a new write of a longer text is refused, with the length and the setting in the sentence, and a run that maps such a text into a typed text input fails that node with the same sentence. Nothing is cut.
- **A size of a value lowered again** leaves what is stored as it is: a node saved with a larger **Size limit** keeps it, and the run counts the size in effect and says so in the step: `Size limit 2097152 bytes is more than the size of a value kept whole now (983040 bytes, Settings > Personal > Execution); 983040 bytes counted`.
- Next to the field the tab shows two limits of the operator, read only: the **Size of a request** (`OPENARTIFACT_MAX_REQUEST_BYTES`) and the **Inputs of a call** (`OPENARTIFACT_RUN_INPUTS_MAX_BYTES`), and what is worth knowing about the sizes. No note stands at the default sizes. When you set **Longest stored output of a step** (or **of an execution**) in **Settings > Personal > Data storage** below a whole value to save disk space, a note says what it cuts: such a value is stored cut after the run, and after a restart, a question or a handover a node whose reference reads it fails and says why.

## Long values that do not fit the run

A text of the content length is allowed, but the context holds 64 KiB for everything. What an agent reports in an answer format and what an action hands back as outputs are held to 16 KiB for the whole document. A longer text is **left out of the data and kept as a file** of the node (`answer_NAME.md`, `output_NAME.md`), and a marker stands in the data. Reading the field as a value, `${node:ID.data.notes}`, gives the **whole text**: the run reads the file for you. The file itself is also there as `${node:ID.file:answer_notes.md}`. The marker never passes for the text: if the file cannot be read, the reading fails and tells you so: The **output** of that agent is not affected by it: `${node:ID.output}` and `output.md` carry every field with its text.

```text
the text of node "Report" (30000 characters, too long to keep in the data of the run) is kept in the file answer_notes.md of the run, which could not be read here
```

[Files](passing-data-files.md) has the reference for reading the file itself.

### What a Code node and a mapping see of a long answer or list

- **A mapping** (`${node:ID.data.items}`, `${node:ID.output}`) always reads the whole value, however long the answer was and however full the run is. You never choose between `.data`, `.output` and `.file:` by size.
- **A Code node** (and an Execute Command node) reads `context["nodes"][NAME]["data"]` with the long texts and lists **back in place**: a field that was left in a file is the text or the list itself, not the marker, and data that the run had to let go of to stay small is there too. This holds up to 1 MiB of such values for one script; if more would come back, a node's data stays as the run stored it, with the marker. A script that checks for `"spilled_to_file"` should still treat a marker as "not available here".
- **`output`** in `context` stays the first 4 KiB with `truncated` set (see [The context in expressions](expressions-context.md)). To give a script a whole output, map it into the script's input file or a variable with a reference.

## Messages

### Data of a Code node too long

```python example=big-data app
result = {"data": {"k": "z" * 1100000}}
```

```text example=big-data-run
Trigger.out -> Make.in
Make.pass -> Output.pass
```

```text expected-error=big-data-run step=Make
The result of the script does not fit: 'data' is longer than 1048576 characters as JSON: put long text in a file or in 'output'
```

**Cure:** put the long part in `output` or a file.

### Output in the context file of a Code node

```python example=big-output app
result = {"output": "a" * 5000}
```

```python example=big-look app
text = context["nodes"]["Make"]["output"]
print(len(text))
print(text[-18:])
```

```text example=big-output-run
Trigger.out -> Make.in
Make.pass -> Look.in
Look.pass -> Output.pass
```

The step **Look** shows that the context a Code node reads holds 4 KiB and a mark, though **Make** wrote 5000 characters:

```text expected=big-output-run step=Look
4115
[output truncated]
```

**Cure:** a script that needs the whole text of another node takes it as a file: the answer of an agent is the file `output.md` (Input files of the Code node, `${node:NAME.file:output.md}`), and a Code node can return a text as a file itself. `context["nodes"]` is for short outputs and the other keys of a result.

### A node fails: the whole output is not kept any more

A reference never hands on a cut text or a mark as the value. When the whole output a reference reads is kept nowhere any more, the node that maps it fails and says which node, why and which setting decides it, for example:

```text
${node.Producer.output}: the whole output of node "Producer" is not kept any more: the stored outputs of this execution are limited and it was removed to make room for later ones (Settings > Personal > Data storage, Longest stored output of an execution)
```

The run keeps the whole outputs of all nodes in memory up to the size of a value and 64 KiB (1 Mi characters by default, the oldest go first) and puts one that went back from its step before a node reads it, together with everything else that node maps. The step of a node whose output a later node maps is kept whole; the stored outputs nothing maps share a bound, and the oldest of them keep only a note. So the message comes from your lower **Longest stored output of a step** (it cuts such a value), a deleted execution, or a mapping added after a question to a node the question did not carry (`node "NAME" has not run yet`). **Cure:** leave the Data storage limit empty, or map the value in the pipeline before the question.

An agent step's note `input `ticket` arrived cut at 4,115 characters (it holds the mark [output truncated])` means the value itself holds the mark: the node that made it cut its own output. The note `input `ticket` arrived as the marker of a text left in the file ...` means the value is the marker of a field that went to a file and not its text. A whole input has no note. The run goes on with what the agent got. **Cure:** map the part you need (`${node:ID.data.FIELD}` or the file) instead of the whole output of a very large answer.

### Variables too large

```text
Invalid vars: the variables would exceed the limit of 32 KiB
```

**Cure:** set the value with an **Edit Fields** node. It needs no cure there: a value that is too long for the variables is kept by the system in a file of the node, and `${var.NAME}` is still the whole value, in every mode. The step adds a note that says which fields: `Note: too long for the variables of the run (32 KiB for all of them): doc (40,000 characters). Each is kept in a file of this node and read back whole by the system, so ${var.NAME} and the data of this node are the whole value`. The message above comes from the other ways to set a variable (the `vars` of an Execute Command node): hand a long text on in `data`, in `output` or as a file there. The variables of a run hold 32 KiB together and one node sets 100 per node at most: an Edit Fields node whose content does not fit even as markers (more than 100 per node, or variables that are already full) leaves it as the one file `json.json` and sets no variable, and its note then names that file.

## Related pages

[The run context](expressions-context.md), [Files](passing-data-files.md), [Lists and loops](lists-and-loops.md) section 4.
