# ADR-179: A file of a run the user persists in the Workbench

**Status:** Accepted  
**Date:** 2026-12-12  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-123](123-the-workbench-of-a-card.md) (a third owner of a file of the Workbench, the limits of the user's files, the lives of a file), [ADR-084](084-data-storage.md) (what deleting executions and the cleaning run leave)  
**Amended by:** —  
**Implemented in:** migration `0109_workbench_persisted`; `models/runs.py` (`WorkbenchFile.source` `persisted`, `origin_number`, `persisted_at`), `engine/workbench.py` (`Workbench.persist`, `persist_execution`, `remove_upload`, `_check_own`, `explorer`, the refusals of a node), `api/workbench.py` (`POST .../{file_id}/persist`, `POST .../executions/{execution_id}/persist`, `DELETE .../{file_id}`, `WorkbenchPersistedRead`), `api/board_tools.py` (`list_workbench`), `static/js/tasks/workbench-view.js`, `static/js/tasks/workbench-model.js`, `static/css/components.css`; `tests/test_workbench_persisted.py`, `tests/test_workbench_persisted_migration.py`, `tests/js/workbench-model.test.mjs`, `tests/e2e/test_workbench_persisted.py`  
**Affected chapters:** guides [execution nodes](../../guides/execution-nodes.md), [concepts](../../guides/concepts.md), [API reference](../../guides/api-reference.md), [security](../../guides/security.md), [UI catalog](../../guides/ui-catalog.md); arc42 [5.3](../arc42/05-building-block-view/05.03-backend-components.md), [8.1](../arc42/08-cross-cutting-concepts/08.01-security.md), [9](../arc42/09-architecture-decisions.md), [12](../arc42/12-glossary.md); the handbook pages `node-workbench`, `executions-retention` and `agents-and-prompts`

Card #631.

## 1. Context

A file a Workbench node writes belongs to the card and to the execution that wrote it ([ADR-123](123-the-workbench-of-a-card.md) §2.4): deleting the execution, by hand or by a rule of the cleaning run, deletes the file. The owner wants to delete and clean executions freely without losing a valuable result. A file the user uploads already lives apart from every execution (ADR-123, addendum of card #368); a file of a run had no way to get there.

## 2. Decision

### 2.1 A third owner: persisted

The user can **persist** a file of a run (the action *Persist*, German *Aufbewahren*). It is detached from its execution: `workbench_files.source` becomes `persisted` and `execution_id` is emptied, as for an upload. So no code that follows an execution sees it: `ON DELETE CASCADE` of `execution_id`, `ExecutionHistory.remove`, the keep and age rules and the storage limits never reach it. What it came from stays: `node_id` and `node_name` as they were, and two new columns, `origin_number` (the number of the execution that wrote it) and `persisted_at` (when the user persisted it). The checks say it: `ck_workbench_files_source` allows `node`, `upload`, `persisted`, and `ck_workbench_files_owner` requires an execution exactly for `node`.

A persisted file cannot be attached to an execution again. The user can persist one file or every file of an execution at once (all or none).

### 2.2 Lifetime

- **Deleting the execution** (by hand, `DELETE /api/tasks/{id}/executions/{execution_id}`, the deletion of several, or a rule or limit of the cleaning run in `engine/storage.py`) **keeps** the persisted file.
- **Deleting the card** deletes it with every other file (`ON DELETE CASCADE` of `task_id`).
- **An archived card** loses it after `storage_workbench_days`, like an upload: `_archived_workbench` already reads the files with a left join on `executions`, so a file without an execution is in it unchanged.
- **The user** deletes it in the window, with a confirmation, through the route that removes an upload.

### 2.3 Whose it is, and names

A persisted file is the user's, like an upload. A node **reads and lists** it (List, Read, `${node:...}` of a Read), but **cannot replace or remove** it: Overwrite and Remove fail with `invalid_input` and the reason `'report.md' was persisted by the user and cannot be replaced by a node: choose another name, or let the user delete it in the Workbench window` (*removed* for Remove).

A name is once per card over runs, uploads and persisted files, with case ignored (unchanged, `path_key`). The owner's decision: a run that writes a name that is taken gets the counter (`report.md` becomes `report-1.md`). The code already did this for every source: `_add` numbers a taken name against all files of the card, whichever execution or source owns them, so **Add without Overwrite is unchanged**. What changed: Overwrite and Remove on a persisted file fail as on an upload. Overwrite between files only runs wrote stays as ADR-123 says: the file of the same or an earlier execution is replaced and passes to the new execution. An upload with a name a persisted file has is `409 name_taken` as before.

### 2.4 Limits

Uploads and persisted files together are the user's files of the card. They share the three limits of the Workbench (`workbench_max_files`, `workbench_max_file_kib`, `workbench_max_total_kib`, the current settings from `engine/limits.load_limits`): persisting is refused (`422 limit_reached`) when the user's files would pass one, and the message says by how much (`The files you uploaded or persisted in this card would be 1200 bytes, 176 bytes more than the 1024 bytes they may be together`; `... the limit is 2, 1 too many`; a file larger than one file may be). An upload now counts the persisted files too (before: the uploads alone), so the messages of an upload say *files you uploaded or persisted*. The files of a run are counted for their execution as before; a persisted file no longer counts there.

### 2.5 The routes

For the browser only, like the upload (`browser_only`: a Bearer header is `403`; not on `/api/v1`, not in MCP, no assistant tool):

- `POST /api/tasks/{id}/workbench/{file_id}/persist` answers the file as the group *Persisted* lists it.
- `POST /api/tasks/{id}/workbench/executions/{execution_id}/persist` persists every file of the execution, all or none, and answers them.
- `DELETE /api/tasks/{id}/workbench/{file_id}` removes an upload or a persisted file (`409 not_an_upload` for a file of an execution).

Refusals: an unknown card, file or execution, or one of another card, is `404`; an upload is `409 not_a_run_file`; a file persisted already `409 already_persisted`; an execution without files `409 no_files`; a file of an execution that has not ended (`queued`, `waiting`, `running`) is `409 execution_running` (a node of it may still replace or remove the file, and a run must not fail because the user clicked); a file a run replaced in the same moment is `409 changed` (the write is conditional on the file still being the execution's).

### 2.6 Reading

The REST view, MCP `list_workbench` and the assistant (the same tool) get the list **`persisted`** beside `uploads` and `executions`: each file with the fields of every file plus `execution_number` and `persisted`. `files` and `bytes` count everything. Read, download, `get_workbench_file` and the node's List and Read do not look at the source, so they see a persisted file as any other.

The readers that tell the sources apart, all checked: `engine/workbench.py` (`explorer`: three groups; `_add`: Overwrite refused on `upload` and `persisted`; `remove`: Remove refused on both; `_upload` and `_persist`: the limits over both; `remove_upload`: both may be removed; `persist`: only `node`), `engine/storage.py` (`_archived_workbench`: no source, a left join), `engine/history.py` (`remove`: by `execution_id`), `static/js/tasks/workbench-model.js` (`findFile`, `isEmpty`, `fileActions`) and `workbench-view.js`.

### 2.7 The window

The window has a group **Persisted** (German *Aufbewahrt*) after *Manual upload* and before the executions, open until the user folds it; under the name of each file a line says where it came from (`From execution #12 · Keep · persisted 12 Dec 2026, 10:00`). The actions at the right of a file's row are one flexible icon list (`components/icon-list.js`, variant `FILE_TOOLS`): *Download* (every file), *Persist* (a file of an execution that has ended), *Remove* (an upload or a persisted file), in that fixed order, only the active ones, no gaps, anchored at the right, with the shared look of the icon buttons. The group row of an execution that has ended has the button *Persist all files of execution #N* beside its toggle. Removing a persisted file asks first, in the dialog of the upload with the title *Remove persisted file*. A refusal is shown under the toolbar with its reason.

### 2.8 Security events

Every persisted file is `workbench.persist` (outcome `ok`; detail: the card number, the name, the size, the number of the execution and the node), a refusal is `workbench.persist` `refused` with its `reason` code (throttled); removing a persisted file is `workbench.persisted_remove`. Never the content.

### 2.9 Migration

`0109_workbench_persisted` rebuilds `workbench_files` (`batch_alter_table`, `recreate="always"`: the two checks change, the two columns are added; the indexes and both foreign keys stay). The guard views are dropped in both directions and made again at every start (the lesson of 0066 to 0072 and 0080). The downgrade keeps a persisted file as an upload (the code of before knows a file of the card without an execution only as that) and drops the two columns. The test runs both directions with the views installed and real rows of both earlier sources.

## 3. Consequences

- Executions can be deleted and cleaned without losing what the user wanted to keep; what the user keeps goes by the same rules as an upload.
- The user's files of a card have one budget. A card that kept many uploads has less room to persist, and the other way round.
- A run never fails because of a click in the window during the run: the files of a running execution cannot be persisted.
- The same pipeline can still replace its own report with Overwrite, as long as the user has not persisted it; once persisted, the run fails with a clear reason when it tries.

## 4. Not built (on purpose)

Attaching a persisted file to an execution again, renaming or editing it, persisting over the API with a token, MCP or the assistant, a counter for Overwrite between runs (the owner may decide it later; then Overwrite would get a counter too), an event of the bus when a file is persisted (the window reads again itself; other windows read again on the next event of an execution).
