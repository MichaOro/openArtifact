# ADR-123: The Workbench of a card: files that a node keeps on purpose, and a read-only view of them

**Status:** Accepted  
**Date:** 2026-12-01  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-084](084-data-storage.md) (a table that the user can see, a new line of the cleaning pass and a new setting), [ADR-039](039-edit-fields-switch-rules-and-run-limits.md) (three run limits more, frozen in the snapshot), [ADR-112](112-error-kind-of-a-node-result.md) (`limit_reached` and `not_found` are used by a file limit and a missing file; no new keyword)  
**Amended by:** —  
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
