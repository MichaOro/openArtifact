# ADR-123: The Workbench of a card: files that a node keeps on purpose, and a read-only view of them

**Status:** Accepted  
**Date:** 2026-12-01  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-084](084-data-storage.md) (a table that the user can see, a new line of the cleaning pass and a new setting), [ADR-039](039-edit-fields-switch-rules-and-run-limits.md) (three run limits more, frozen in the snapshot), [ADR-112](112-error-kind-of-a-node-result.md) (`limit_reached` and `not_found` are used by a file limit and a missing file; no new keyword)  
**Amended by:** [ADR-179](179-a-file-of-a-run-the-user-persists-in-the-workbench.md) (a file of a run the user persists, card #631), [ADR-178](178-the-sizes-a-user-sets-are-read-from-one-place.md) (addendum 1: the list of a Workbench node follows the size of a value kept whole; the Execution tab gets the column *Sizes* beside its limits)  
**Implemented in:** migration `0092_workbench`; `models/runs.py` (`WorkbenchFile`), `engine/workbench.py` (the rules and the operations), `engine/workbench_runner.py` (the node), `engine/executors.py` (`_workbench`, `Limits.workbench`), `engine/limits.py` (`workbench_max_*`, `WorkbenchLimits`), `engine/context.py` (`RunView.workbench`), `engine/runner.py`, `engine/storage.py` (`workbench_files`, `storage_workbench_days`), `engine/history.py`, `engine/dry_run.py`, `graph/preflight.py`, `graph/nodes/workbench.yaml`, `graph/nodes/_menu.yaml`, `api/workbench.py`, `api/settings.py`, `ui/forms/personal.yaml`, `web/navigation.py`, `static/js/tasks/workbench-view.js`, `static/js/tasks/workbench-model.js`, `templates/components/workbench_modal.html`  
**Affected chapters:** guides [execution nodes](../../guides/execution-nodes.md), [concepts](../../guides/concepts.md), [configuration](../../guides/configuration.md), [API reference](../../guides/api-reference.md), [security](../../guides/security.md), [UI catalog](../../guides/ui-catalog.md); arc42 [5.3](../arc42/05-building-block-view/05.03-backend-components.md), [8.1](../arc42/08-cross-cutting-concepts/08.01-security.md), [9](../arc42/09-architecture-decisions.md), [12](../arc42/12-glossary.md)

Card #241, the second stage of #232. Design: `docs/superpowers/specs/2026-11-30-execution-workspace-design.md` (branch `docs/workspace-concept`), cut down by the owner's decisions 1 to 5 of the card.

## 1. Context

The files a node returns live in `run_files` ([ADR-119](119-files-of-an-execution-and-input-files-for-the-code-node.md)) for the execution that made them and are gone when it ends. A user who wants to keep one (a report, a list, a result the next run reads) had no way to say so, and a file that is kept without being asked for would grow the database by itself. The owner's rule is the same as for every other store ([ADR-084](084-data-storage.md)): **nothing is kept automatically; what is kept is kept because the user said so, and goes by rules the user knows and has set.**

## 2. Decision

### 2.1 A node keeps files, nothing else does

A node of the kind **`workbench`** (*Workbench*, cluster *Data*, *On Pass* / *On Fail*, [Retry](073-retry-on-fail.md), guards, no secret) has four operations, chosen like those of the Artifact node:

| Operation | Does | Result |
|---|---|---|
| **Add** | keeps the text of *Content* as the file *File name* | `data.path`, `requested`, `size`, `renamed`, `replaced` |
| **Remove** | deletes the file *File name* | `data.path` |
| **List** (default) | lists the files of the card | `data.files`: a real list ([ADR-120](120-lists-are-arrays-in-data.md)) of `{path, size, format, written, modified}`, and `data.count`. **Never content.** |
| **Read** | hands the file *File name* to later nodes | a file of the node's result: `${node:ID.file:PATH}` and the input files of a Code node work as for the files of a Code node; `data.path`, `size`, `files` |

*Content* is any text with the usual references ([ADR-114](114-nested-references-suggestions-and-artifact-navigation.md)): a file of another node (`${node:ID.file:PATH}`) or a value (`${node.NAME.output}`). *File name* takes references too, so the name picked from a List (`${node:ID.data.files.0.path}`, or a variable) goes straight into Read or Remove. A `${secret:...}` is refused when the node is saved ([ADR-102](102-secrets-only-through-credentials.md)); the Workbench is a store the user can read and download.

**Effect:** List and Read read and run in a dry run; Add and Remove write and are skipped with a sentence that names the file ([ADR-086](086-dry-run.md)).

### 2.2 A taken name is never overwritten by itself

The setting **Overwrite** is off by default. A name that is taken (case does not tell names apart, so `A.md` is `a.md`) gets `-1`, `-2` ... before its ending: `hello.txt` becomes `hello-1.txt`; `archive.tar.gz`, `archive.tar-1.gz`. The run goes on, nothing is lost, and the new name is **in the result** (`data.path`, `data.renamed`, `data.requested`) **and in the reason of the step** ("Note: 'hello.txt' is taken in the Workbench, so the file was kept as 'hello-1.txt'"). With Overwrite on, the file is replaced: it keeps its time of writing, gets a new time of change and the new writer (execution and node). A later node whose reference names the old name and finds another file may fail: that is a valid failure, and the file is in the view for the user to look at.

**The note of the execution.** The card asked whether the application has a place for notes of an execution. It has none: `executions.note` is one text that says why an execution stopped or failed, not a list. The sparsest honest way is the reason of the step (it is part of the execution, shown in its history and on the flow page) together with the result; **no entry of the card's history is written** (the history knows kinds of entries that the page draws; a new kind would be a change of the history, not of this card). If the owner wants it there, it is one kind of entry and one line in `activity-model.js`.

### 2.3 Text only, three limits, a path of plain names

- **Text only:** a string that is valid UTF-8 without NUL; a value that is not text is refused with the rule in the reason (`invalid_input`). No binary files.
- **The path** follows the rules of every file path (`runtime/file_paths.py`: relative, plain names, no `..`, at most 200 characters and 8 levels); a file cannot also be a folder of another (`a` and `a/b`).
- **Limits per execution**, the owner's defaults, **editable** and **frozen with the execution** like `max_steps` ([ADR-039](039-edit-fields-switch-rules-and-run-limits.md)): `workbench_max_files` (default 50, 1 to 1000), `workbench_max_file_kib` (1024, 1 to 10240), `workbench_max_total_kib` (5120, 1 to 102400). They are counted over the files **the execution wrote** (a file replaced by another execution passes to that one). They are on *Settings > Personal > Execution* with the other run limits and in `PUT /api/settings/run-limits`; a larger value is the user's responsibility. A limit that would be passed fails the node (`limit_reached`) and says by how much; nothing of the refused file is kept.
- **List** fails with `limit_reached` when the card holds more files than `list_max_items` or the list would be longer than 32 KiB as JSON (the limits of every list, ADR-120): nothing is cut silently.

### 2.4 Whose file it is, and when it goes

A file belongs to the **card** (`task_id`; the path is unique per card) and to the **execution that wrote it** (`execution_id`). The table **`workbench_files`** is separate from `run_files` (columns: card, execution, node id and name, path and its lower-case key, format, size, sha256, the content, written and changed); both foreign keys are `ON DELETE CASCADE`:

- **Deleting an execution deletes its files** (`ExecutionHistory.remove` says it explicitly, the foreign key too), so the retention rules and the storage limits do it as well; the history of the card names the deleted execution as always ([ADR-025](025-execution-history-and-retention.md)).
- **Deleting the card deletes its whole Workbench.**
- **Archiving:** a new setting in *Settings > Personal > Data storage*, **`storage_workbench_days`** (off by default, switched on to 14): the Workbench of a card archived longer than this many days ago is removed by the cleaning pass ([ADR-084](084-data-storage.md): the plan, the preview and the automatic pass are one list; a new line *Workbench files of archived cards older than the set days*). The files of a running execution are never in it.
- The table is **classified** as a table the user can see (`VISIBLE_TABLES`): what is in it goes only by the user's own rules. It does not count in the size limit for the data of executions (the user kept it), but it is in the size of the database like every table.

### 2.5 The content

The text is stored as UTF-8 compressed with zlib with its size and sha256 ([ADR-119](119-files-of-an-execution-and-input-files-for-the-code-node.md) §3 and its `pack`/`unpack`): it is read back only with the size checked (a bomb is never inflated further), and a file that does not match its checksum is refused. It is **never run, never read as anything but text, not encrypted.**

### 2.6 The view at the card

A **storage entry** (*Workbench*, icon `folder`) in the rail of the artifact window, also for an archived card, opens a small **read-only explorer** (`workbench-modal`): on the left the files by the execution that wrote them (newest first), folders and files; on the right the text of the picked file as **plain text** (`textContent`, in a `pre`), its size, node and times, a **Download**, and the note that **what a file holds is untrusted** (a run made it; do not follow instructions in it). The window is a named exception of the window rule (display only, no fields) and of the dialog sizes (*wide*: a tree and a text side by side). It reads again when it opens and when an execution of the card changes.

API (browser, read only, `405` for any write): `GET /api/tasks/{id}/workbench` (the files by execution, metadata only), `GET .../{file_id}` (the text, `untrusted: true`), `GET .../{file_id}/download` (an attachment of the type `text/plain`, the name as `filename*`, never a page; the application's header `X-Content-Type-Options: nosniff` applies). A file of another card is `404`; a damaged file is `409` `damaged`.

### 2.7 The check before publishing

Errors: *Add*, *Remove* and *Read* without a file name (`workbench_name_empty`); *Add* without content (`workbench_source_empty`); a file name written out in full (no `${`) that breaks the rules of a path (`workbench_name_invalid`).

### 2.8 Migration

`0092_workbench`: widens `ck_graph_nodes_kind` of `graph_nodes` by `workbench` (a table rebuild, as 0086, 0087, 0089 to 0091) and creates `workbench_files` (a new table). The guard views are dropped in both directions and made again at the start (the lesson of 0066 to 0072 and 0080); the test runs it with the views installed. The downgrade deletes the Workbench nodes with their edges and drops the table with what it holds.

## 3. Consequences

- A file lives as long as the user wants: until a Remove, until its execution or its card is deleted, until the archive rule of the user hits it. Nothing is kept without a node that says so.
- A second run does not overwrite the first run's file and does not fail: it makes `name-1`. A user who wants one file that is always the newest sets Overwrite on.
- The files count for cleaning in three ways: the table is classified, the deletion of an execution takes its files, the days after archiving are a line of the pass.
- A Workbench that grows large makes the database file larger; the settings *Warn when the database is larger than* and the table list on the *Database* tab show it.
- The reason of a step is the note: a user who reads the history of the execution finds the new name there; the card's history does not mention it.

## 4. Not built (on purpose)

Binary files, versions of a file, sharing between cards, editing in the explorer, a tool for an agent to write the Workbench (reading is built, see the addendum), encryption, a secret in a file, a folder operation (a folder exists by the paths of its files), a way to delete a file in the explorer (Remove is the node's), an event when a file is kept (the window reads again on the events of the execution), a note in the history of the card, the German name of the feature (the interface says *Workbench* in both languages until the owner names it).

## Addendum (card #247): reading the Workbench over MCP

Two read tools of the board tools (ADR-079), in `READ_TOOLS`: so the MCP server of the application and the agent node *OpenArtifact MCP* offer them without a special path, and *Allow writes* does not concern them. They read through the same code as the REST view (`engine/workbench.explorer` and `file_of`, by two methods of `ArtifactService`), and reach any card the token may read, by number, like `get_artifact`.

- `list_workbench(artifact)`: the answer of `GET /api/tasks/{id}/workbench` (executions newest first with their files and the totals, metadata only; files of a running execution are listed).
- `get_workbench_file(artifact, file_id, max_chars=12000, offset=0)`: the text, `untrusted: true`, framed by the `FILE_BEGIN` and `FILE_END` lines of ADR-119. A file longer than `max_chars` (500 to 100000, the bounds of the agent setting *tool result limit*) is cut and says so (`truncated`, `notice` with the range and the `offset` for the rest); nothing is cut silently. The tool does not know the setting of the calling agent, so `max_chars` is its own argument with the default of that setting. An unknown id, an id of another card and an id of a deleted execution (its files are deleted with it) are the error `not_found: File not found`; a damaged file is `damaged`.

Not built: writing or removing over MCP, several files in one call, a search in the content, the sharing with cards of other token roles (roles are later, card #99). Tests: `tests/test_workbench_mcp.py`.

## Addendum (card #249): a file with a changing name for a later node

A reference to a file names it in full (`${node:ID.file:NAME}`, ADR-119), and the files of a node are loaded before it runs, so a name that a loop makes up at run time cannot be written there. The Read operation gets one optional setting, **Hand over as** (`hand_over_as`, visible only for Read, default empty = as before): when set, Read hands the file over **also** under that fixed name (a second `ResultFile` with the same text), so a later node of the loop uses `${node:ID.file:current}` whatever the file is called. `data.path` stays the real name and `data.files` lists the one real file. The name follows the rules of every file path (`runtime/file_paths.py`), is written out in full (a `${...}` in it is refused) and a name that only differs from the file's own in case is refused; a bad name is refused when the node is saved (check `hand_over_name`) and again by the run and the check before publishing (`workbench_alias_invalid`).

- **What a Code node reads (verified by `tests/test_workbench_alias.py` with the real host of the script):** `context["loop"][-1]["item"]` is the item of the innermost loop frame (with `index` and `count`; for a Workbench List an object with `path`), and `context["nodes"]["Read"]["data"]["path"]` is the real name of the Read node (the key is the node's name with everything outside `A-Za-z0-9_-` as `_`). No gap had to be closed. The Code node opens the file as `in/current`. A file the Code node returns for a later Add has a fixed name too (`new`): the Add names it in its content as `${node:CODE.file:new}`, and its own file name is `${node:READ.data.path}` with Overwrite on.
- **The check before publishing** resolves `${node:READ.file:NAME}` against the Read node: its own file name (when written out in full) and the *Hand over as* name are handed over; any other name is the error `file_not_handed` (it says what is handed over); a Read whose file name holds a reference hands over only the fixed name for certain, so another name is the warning `file_name_varies`; another operation than Read is `node_no_files`. The manifest says `produces_files: true`, so the editor offers `file:` after a Workbench node.
- **Two hints in messages:** a name that looks like a whole item of a list (starts with `{` and holds `"path"`) gets "Did you mean ${loop.item.path}?" with the reason; a reference that finds a Workbench Read that returned exactly one other file adds "Hand over under a fixed name with 'Hand over as' (Workbench Read)".
- **Worked example** (also in the help of the setting): For Each over Workbench List -> Read (File name `${loop.item.path}`, Hand over as `current`) -> Code (Input files `${node:Read.file:current}`, opens `in/current`, returns the new text as `new`) -> Add (File name `${node:Read.data.path}`, Content `${node:Code.file:new}`, Overwrite on) -> Next item.

Not built: the setting on other nodes, references inside references, patterns in a path, several files for one Code node at once. Tests: `tests/test_workbench_alias.py`.


## Addendum (card #368): the user uploads a text file

Until now only a node wrote the Workbench. The user can now put a file there from the browser, in the Workbench window of the card (a button *Upload* and dropping files on the window).

- **Owner: the card, not an execution.** The table `workbench_files` (migration 0101) gets `source` (`node` or `upload`) and `execution_id` is empty exactly for an upload (a check, `ck_workbench_files_owner`); an upload has no node (`node_id` and `node_name` are empty). The alternative was a pseudo execution "manual upload" per card in `executions`. It was refused after reading the code: such a row would have to be left out by the history of the card, the global execution list and its filters, the counts of the page overview, the keep rules and the age rules of the cleaning pass, "delete finished executions" and the queue (`queued`, `waiting`), and every future place that counts executions would have to remember it. With an empty `execution_id` no execution code can see an upload at all: deleting executions (`ON DELETE CASCADE` follows the execution id) and the keep and age rules never touch it. The one place that must know uploads is the cleaning pass of archived cards (`engine/storage.py`, `_archived_workbench`): its join with `executions` became a left join, so an upload goes after `storage_workbench_days` like every file of an archived card. Deleting the card deletes its uploads (`ON DELETE CASCADE` of `task_id`).
- **The route** `POST /api/tasks/{id}/workbench/upload` is for the browser only (`browser_only`: a request with a Bearer header is `403`; not on `/api/v1`, not in MCP; the assistant has no tool for it and still only reads). The body is JSON, `{name, content_base64}`, because the cross-site guard accepts only JSON bodies and the server must see the bytes to judge them; the body limit of this one path is 15 MiB (the largest file the settings allow, 10 MiB, as base64), the real limit is the setting `workbench_max_file_kib` and the answer for a larger file is `422 too_large`.
- **The check is of the content, not of the name.** The bytes must be valid UTF-8 without NUL (§2.3); a PDF, an image (PNG, JPEG, GIF, WebP, TIFF by their first bytes) and any other binary are refused with `422 binary_file` and the hint "binary file; only text files are accepted"; the ending of the name is only a hint (`md`, `markdown`, `txt`, `csv`, `tsv`, `json`, `yaml`, `yml`, `xml`, `log`, `drawio`, `svg` are the usual ones, any other ending with valid text is taken). A draw.io file (content with `<mxfile`) whose `<diagram>` holds compressed text (Base64 of a deflated diagram, not XML) is refused with `422 drawio_compressed` and says how to save it uncompressed (*File > Properties > Compressed off*); a plain one and SVG (text) are taken. The name follows the rules of every file path (`422 bad_name`).
- **A taken name is never overwritten.** Case does not matter (as in §2.2). The answer is `409` with the code `name_taken` and a free name as `suggestion` (`name-1.ext`); the window opens a dialog to rename and uploads again under the new name. A name that would be a file and a folder of another file is `name_taken` too, without a suggestion.
- **Limits** are those of §2.3 (`workbench_max_files`, `workbench_max_file_kib`, `workbench_max_total_kib`, the current settings), counted over the uploads of the card alone, as the files of one execution are counted for a node: `422 limit_reached`. A node's files and the uploads do not eat each other's room.
- **Reading.** An upload is a file of the card like any other: the Workbench node's List and Read, the REST view, the download and the read tools of MCP and the assistant (`list_workbench` has a new list `uploads` beside `executions`) see it. A node can **not** replace (Overwrite) or remove an upload: the user's file is not a node's to change; Add with a taken name is numbered as always, and Remove and Overwrite fail with `invalid_input` and say so.
- **Removing.** The window offers a removal (with a confirmation) for the files the user uploaded, and only for them: `DELETE /api/tasks/{id}/workbench/{file_id}` is for the browser only, `204`, and `409 not_an_upload` for a file a node wrote (the window had no deletion before; without this an upload could never be taken back except by deleting the card or waiting for the days after archiving).
- **Security events.** Every upload writes `workbench.upload` (outcome `ok`, or `refused` with the `reason` code, throttled like other refusals) and every removal `workbench.upload_remove`: the target is `#number` of the card, the detail holds the card number, the name and the size, never the content.

Not built: several files in one request (the window sends one request per file), folders, editing a file, a PDF text extraction (a card of its own if the owner wants it), a file type list that can be changed. Tests: `tests/test_workbench_upload.py`, `tests/test_workbench_upload_migration.py`, `tests/js/workbench-model.test.mjs`, `tests/e2e/test_workbench_upload.py`.

## Addendum: files chosen while a card is created

The dialog that creates a card has a Workbench entry too (ADR-114, section 5). It opens a window of its own, not this read-only explorer: the files are only chosen there and kept in the browser's memory, with the limits of an
upload to a saved card (text only, the size of one file, the number of files and the total of `workbench_max_*`, a name once with case ignored). Nothing reaches the server before the card exists; then each file is sent to
`POST /api/tasks/{id}/workbench/upload` as above, one request each. A file the server refuses leaves the card as it is and is named in an error of the board; cancelling the dialog drops the files, so the server never
held anything to clean up. Tests: `tests/js/workbench-draft-model.test.mjs`, `tests/e2e/test_create_rail.py`.

## Update (2026-12-12): the list of files

The list of a Workbench node may be 960 KiB as JSON, as every list (it was 32 KiB; [ADR-142](142-one-standard-length-for-content-strings-and-long-values-are-files.md), second pass).

## Update (2026-12-12): a file of a run the user persists

A file a node wrote can be persisted by the user (card #631): it leaves its execution for the group *Persisted*, stays when the execution is deleted and is the user's like an upload (a node cannot replace or remove it; uploads and persisted files share the limits). Section 2.4 and the addendum of card #368 hold for it as for an upload. See [ADR-179](179-a-file-of-a-run-the-user-persists-in-the-workbench.md).

## Note (2026-12-12, card #645)

The limits of an execution a user sets live in two tabs: the run limits and the sizes in *Settings > Personal > Execution* (ADR-039,
[ADR-178](178-the-sizes-a-user-sets-are-read-from-one-place.md)), the limits of what is stored in *Data storage* ([ADR-084](084-data-storage.md)). Since
ADR-178 addendum 2 the most of the two Data storage limits of a stored output follows the *Size of a value kept whole* of the Execution tab; the Workbench
limits of this record are unchanged.

## Addendum (card #578): a link to one file

The owner put the download address of a file into a card and a click opened a new tab with the raw text. A link to a file is wanted in a card's text and in comments, but it must stay in the application: the Workbench window on that file, to read and download it, and a notice instead of an error when the file is gone.

- **A link means one file by its `id`,** never by its name: Overwrite keeps the row and so the id, and a persisted file keeps it too ([ADR-179](179-a-file-of-a-run-the-user-persists-in-the-workbench.md)). A file that is gone is said so; the link never reaches another file that later got the same name.
- **The address** is `/artifacts/<number>/workbench/<file id>` (the number or the id of the card). It is a real page address: `GET /artifacts/{ref}/workbench/{file_id}` answers `303` to the board's own deep link `/?artifact=<ref>&workbench=<file id>` (both values encoded into the query, never into a path; `include_in_schema=False`). The card had proposed that the address itself is the page; the board's existing deep link `/?artifact=12` was reused instead of a second way to draw the board, so the address bar shows the board's address once it has opened. The board reads the card (`GET /api/tasks/{ref}`, which takes a number or an id and also finds an archived card), checks the file in the card's list and opens the card as from the board (an archived one read only, as the archive opens it), then the Workbench on the file: its group is opened and the file is read.
- **Copy link** (the icon `link`, *Copy link*, German *Link kopieren*) copies a Markdown link `[path](origin/artifacts/<number>/workbench/<id>)` with the address of the instance the browser uses. It is the first entry of every file row's flexible icon list `FILE_TOOLS` (`link` 5, before `download` 10, `persist` 20, `remove` 30: the list grows to the left from its anchor, so the entries that were there keep their places) and stands before the Download of the open file. It is the copy button of the long texts (`CopyButton`, a new option `icon`) with its tick and its message where the clipboard is not allowed. A mark in the path (`]`, `*`, `_`, a backtick, `|`, a backslash) gets a backslash, so the link shows the path as it is ([ADR-077](077-markdown-in-long-texts.md), its addendum on links to a file).
- **A click on a link** in a card's text, a comment, the archive or an answer of the assistant opens the Workbench of the link's card on the file over what is open, in the same window (a link to a file of another card opens that card's Workbench); closing it returns to where the user was. A click with a modifier key or the middle button is the browser's: a new tab gets the address above. The written download address `/api/tasks/{id}/workbench/{file id}/download` is read as the same link, so the links written before keep working and open the window instead of a raw text.
- **A file or a card that is gone is a notice, not an error:** *File no longer available* with the reason as far as it is known and one button, *OK*; nothing else opens and the window below stays. There are no tombstones and none were added: whether a file never was, was removed, or went with its execution or the cleaning of an archived card is not known, so the notice names these possible reasons; a card that does not exist is said as such. The notice is the Workbench's existing confirmation window (`delete-upload-modal`) as a notice (`blocked`), with a new option of `ConfirmDialog`, `closeLabel`, for the *OK*.
- **The read routes give the reason as a code, additively:** `GET .../workbench`, `GET .../workbench/{file_id}` and `.../download` answer an unknown card with `404` `card_gone` (detail `Artifact not found`, as before) and a file that is not in the card's Workbench (unknown, of another card, gone with its execution) with `404` `file_gone` (detail `File not found`). The board reads the card first, so a deleted card is `card_gone` there too. Nothing answers `500`.
- **The assistant and agents** can write such a link when they know the id (`list_workbench` gives it); no tool was added for it.

Not built: a link to a file by its name or to a folder, a link that opens the Workbench without the card's window when the address is typed, a tombstone of removed files, the card's number in the title of the Workbench window. Tests: `tests/test_workbench_links.py`, `tests/js/workbench-link-model.test.mjs`, `tests/js/workbench-model.test.mjs`, `tests/e2e/test_workbench_links.py`.
