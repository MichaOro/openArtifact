---
id: node-workbench
title: The Workbench node
summary: Keep, remove, list and read the text files of a card from a pipeline, how a taken name is handled, what each operation leaves, and the limits and messages.
order: 960
since: 0.2.0
tags: [workbench, files, add, remove, list, read, hand over, data nodes]
---

# The Workbench node

Every card has a **Workbench**: a set of text files that belong to the card and outlive any run. The **Workbench** node (group **Data**) keeps, removes, lists and reads those files from a pipeline. A second run on the same card finds what the first one kept. Files a node leaves as the result of a step (the `files` of a Code node) exist only until the execution ends; the Workbench is the place for what you want to keep.

Use the Workbench node to keep a report, a draft or a list of results with the card, and to hand a kept file to later nodes. Do not use it for secrets (a `${secret:...}` is refused when the node is saved), for binary files (only text is kept: no NUL character, valid UTF-8) or for values the next node only needs once (use [Edit Fields](node-set.md) or a variable). The files you upload by hand in the card window are in the same Workbench, and so are the files of a run you persisted; a node can read them but not replace or remove them.

## Settings, ports and result

<!-- node-reference: workbench -->
Keeps text files with the card, so they outlive the execution. Add keeps a file, Remove deletes one, List gives all files as a list, Read hands one file to later nodes.

Found in the + menu under Data.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Operation | `operation` | choice: `Add`, `Remove`, `List`, `Read` | List | Core | Add keeps a file, Remove deletes one, List gives the files with size, type and times (no content), Read hands one file to later nodes. |
| File name | `file_name` | text, up to 200 characters | empty | Core | The name of the file, folders allowed (notes/a.md). May hold ${node...} references, for example a path from List. Shown only when Operation is `Add`, `Remove`, `Read`. May hold references. |
| Hand over as | `hand_over_as` | text, up to 200 characters | empty | Optional | Also hands the file over under this fixed name, so a later node reads ${node:ID.file:NAME} whatever the file is called. Empty: only under its own name. Shown only when Operation is `Read`. |
| Content | `source` | text, several lines, up to the [content length](references-limits.md) | empty | Core | The text to keep: a file of another node (${node:ID.file:PATH}) or any text with ${node...}, ${var...} or ${card...} references. Text only, no secrets. Shown only when Operation is `Add`. May hold references. |
| Overwrite | `overwrite` | on or off | off | Core | Off: a name that is taken gets -1, -2 and so on, and the new name is in the result. On: the file is replaced. Shown only when Operation is `Add`. |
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
- Keys of its data that the editor suggests when you write a reference to it: `path`, `requested`, `size`, `renamed`, `replaced`, `files` (a list), `count`. Which of them a run really leaves can depend on the settings; the text of the page says it per setting.
- It can return text files that later nodes refer to.
- If the node fails, its result carries a `reason` (text) and an `error_kind` (a short keyword from one list that all nodes share); the setting If the node fails decides whether the run stops or goes on.
<!-- /node-reference -->

The operation decides which of the other settings are shown: **File name** for Add, Remove and Read; **Content** and **Overwrite** for Add; **Hand over as** for Read.

Add makes the name safe: each character of a value that is not a letter, a digit, `.`, `_`, `-` or a space becomes `_`, a `/` too, so a value makes no folder unless it is a file that is there (`a_${now}.md` becomes `a_2026-12-15T09_15_00Z.md`). A `/` you type stays a folder mark. The last part is cut to 100 characters and keeps an ending such as `.md`. The step notes the change.

## The four operations

| **Operation** | What it does | Output | Data |
|---------------|--------------|--------|------|
| `Add` | Keeps the text of **Content** as the file **File name** (folders allowed: `notes/a.md`). | `Kept report.md (9 bytes)` or `Replaced report.md (9 bytes)` | `path`, `requested`, `size`, `renamed`, `replaced` |
| `Remove` | Deletes the file. | `Removed report.md` | `path` |
| `List` | Lists all files, without their content. | `2 files` | `files` (a list), `count` |
| `Read` | Hands the file to later nodes as a file of this node. | `Read report.md (9 bytes)` | `path`, `size`, `files` (path, size, sha256) |

**Content** may be any text with `${...}` references, or the file of another node: `${node:ID.file:report.md}` (pick it from the list the editor offers after `${`). A name is case-insensitive: `Report.md` and `report.md` are one file.

### A name that is taken

With **Overwrite** off, a new name is numbered: `report.md` becomes `report-1.md`, then `report-2.md`. Nothing is renamed silently: the new name is in `data.path` and the note of the step says so.

```text example=wb-keep
Trigger.out -> Keep.in
Keep.pass -> Again.in
Again.pass -> Files.in
Files.pass -> Output.pass
```

```text setting=wb-keep.Keep.file_name
report.md
```

```text setting=wb-keep.Keep.source
Draft one
```

```text setting=wb-keep.Again.file_name
report.md
```

```text setting=wb-keep.Again.source
Draft two
```

The nodes are Workbench nodes: **Keep** and **Again** have the operation `Add`, **Files** the operation `List`. The step **Keep** shows

```text expected=wb-keep step=Keep
Kept report.md (9 bytes)
```

and the step **Again** the new name, its data and the note:

```text expected=wb-keep step=Again
Kept report-1.md (9 bytes)
```

```json expected-data=wb-keep step=Again
{"path": "report-1.md", "renamed": true, "replaced": false, "requested": "report.md", "size": 9}
```

```text expected=wb-keep step=Again reason
Note: 'report.md' is taken in the Workbench, so the file was kept as 'report-1.md'
```

```text expected=wb-keep step=Files
2 files
```

The files of the card are now:

```text expected=wb-keep files
report-1.md: Draft two
report.md: Draft one
```

`data.files` of **Files** is a list with, for each file, `path`, `size` (bytes), `format` (the ending of the name, for example `md`), `written` and `modified` (UTC, ISO 8601 with a `Z`). It can be used in [For Each and Join List](lists-and-loops.md). With **Overwrite** switched on, the second step would show `Replaced report.md (9 bytes)` and only one file would remain.

### Reading a file for later nodes

**Read** hands the file to the nodes after it as `${node:ID.file:PATH}`, the way the files of a Code node are handed on. **Hand over as** also hands it over under a fixed name, whatever the file is called; that is what a loop needs, because the name of the item changes and the node that reads it must not know it. Without a name, only the file's own name works.

```text example=wb-read
Trigger.out -> Keep.in
Keep.pass -> Read.in
Read.pass -> Show.in
Show.pass -> Output.pass
```

```text setting=wb-read.Keep.file_name
notes/a.md
```

```text setting=wb-read.Keep.source
alpha
```

```text setting=wb-read.Read.file_name
notes/a.md
```

```text setting=wb-read.Read.hand_over_as
current
```

```text setting=wb-read.Show.text
${node:Read.file:current}
```

**Show** is an Artifact node (**Add comment**). The step **Read** shows

```text expected=wb-read step=Read
Read notes/a.md (5 bytes), handed over as current
```

and the card gets the comment

```text expected=wb-read comments
alpha
```

**Hand over as** is a fixed name: a `${...}` in it is refused when the node is saved (`The name is fixed: write it out (for example current), without a ${...} reference`).

## Typical mistakes

| Mistake | Reason shown (kind) | Cure |
|---------|---------------------|------|
| No **File name** | `No file name is set: say which name the file gets` (Add), `No file name is set: say which file to use` (Remove, Read) | Write the name. |
| No **Content** | `No content is set: say which text to keep` | Write the text or a reference. |
| A file that is not there | `There is no file 'x.md' in the Workbench (it has: report.md)` or, when it is empty, `There is no file 'x.md': the Workbench of this card is empty` (`not_found`) | Use **List** to see the names. |
| A name that is not allowed | `The file name is not allowed: The path '../x.md' has an empty, '.' or '..' part: only plain names are allowed` | Plain names and folders only. |
| A file the user uploaded | `'a.md' was uploaded by the user and cannot be replaced by a node: choose another name, or let the user remove it in the Workbench window` | Another name, or remove the upload in the card window. |
| A file the user persisted, with **Overwrite** on | `'report.md' was persisted by the user and cannot be replaced by a node: choose another name, or let the user delete it in the Workbench window` | Another name, or delete the persisted file in the card window. |
| A file the user persisted, with **Remove** | `'report.md' was persisted by the user and cannot be removed by a node: choose another name, or let the user delete it in the Workbench window` | Delete it in the card window. |
| A file too big | `'a.md' is 2000 bytes; one file may be at most 1024 bytes (Settings > Personal > Execution)` with the limit at its lowest (`limit_reached`) | Keep less, or ask the operator to raise the limit. |

```text example=wb-missing
Trigger.out -> Keep.in
Keep.pass -> Drop.in
Drop.pass -> Output.pass
```

```text setting=wb-missing.Keep.file_name
report.md
```

```text setting=wb-missing.Keep.source
Draft one
```

```text setting=wb-missing.Drop.file_name
x.md
```

```text expected-error=wb-missing step=Drop
There is no file 'x.md' in the Workbench (it has: report.md)
```

Here **Keep** adds `report.md` (content `Draft one`) and **Drop** is the Workbench node with the operation `Remove`. Connect **On Fail** (setting **If the node fails**: **Error output**) to carry on after such a failure.

## Keeping a file when its execution is deleted

A file a node keeps belongs to the execution that wrote it: when that execution is deleted, by hand on the page **Executions** or by a retention rule or a limit of *Data storage*, its files go with it. To keep one, open the Workbench of the card (the storage entry of the card's window) and click **Persist** (the bookmark icon) on the file, or **Persist all files of execution #N** on the row of the execution. This works once the execution has ended.

A persisted file moves to the group **Persisted** (German *Aufbewahrt*). The line under its name says where it came from: `From execution #N · Keep · persisted …` (N is the number of the execution). From then on:

- deleting the execution, by hand or by a rule, leaves it;
- deleting the card deletes it, and so do the days after archiving (*Delete the Workbench of an archived card after (days)*), as for every file of the card;
- you delete it in the window (the trash icon, with a confirmation);
- it cannot be attached to an execution again.

A persisted file is yours, like a file you uploaded. A node reads and lists it, but cannot replace or remove it (see the mistakes above). A name exists once per card: when a later run keeps `report.md` and a persisted `report.md` is there, the run's file becomes `report-1.md`. Between files that only runs wrote, **Overwrite** works as before.

Uploaded and persisted files together count against the limits below (number of files, one file, all together). Persisting more is refused with the reason and by how much, for example `The files you uploaded or persisted in this card would be 1200 bytes, 176 bytes more than the 1024 bytes they may be together (600 bytes are kept already; Settings > Personal > Execution)`.

## Linking to a file

In the Workbench window, **Copy link** (the chain icon) on a file's row or beside **Download** copies a Markdown link such as `[report.md](https://your-instance/artifacts/12/workbench/<id>)`. Paste it into the text of a card or a comment. A click on it opens the Workbench of that card on the file, in the same window; the link may point to another card. A download address of a file written earlier works the same way.

The link means this one file, not its name. It keeps working when the file is overwritten or persisted. When the file is gone (its execution was deleted, it was removed, or the Workbench of an archived card was cleaned up) or its card was deleted, a notice says that the file is no longer available; **OK** closes it and you stay where you were. The address also works in the address bar: it opens the board, the card and the file.

## Limits

Set by the operator in *Settings > Personal > Execution* and frozen when an execution starts:

| Limit | Default | Range |
|-------|---------|-------|
| Files that the nodes of one execution keep | 50 | 1 to 1000 |
| One file | 1 MiB | 1 KiB to 10 MiB |
| The files of one execution together | 5 MiB | 1 KiB to 100 MiB |
| Files in a **List** | the list limit of the run (200 by default) and the size of a value kept whole (960 KiB of JSON by default) | `limit_reached` when exceeded |
| **File name**, **Hand over as** | 200 characters | |

A text over the limits is refused, never cut. An operator can also let the Workbench of an archived card be deleted after a number of days (*Data storage*, **Delete the Workbench of an archived card after (days)**).

## Related pages

- [Lists and loops](lists-and-loops.md): go through the files of the Workbench with For Each (a worked example).
- [Edit Fields in three modes](edit-fields.md): the files `text.md` and `json.json`.
- [Data and transformation nodes](data-nodes.md): which node for which transformation.
