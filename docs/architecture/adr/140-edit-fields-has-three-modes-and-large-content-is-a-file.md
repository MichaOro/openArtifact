# ADR-140: Edit Fields has three modes, and content that does not fit the variables is a file

**Status:** Accepted  
**Date:** 2026-12-05  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** —  
**Amended by:** —  
**Implemented in:** `openartifact/engine/fields.py` (`run_set`, `parse_json_fields`, `variable_names`), `openartifact/engine/context.py` (`fits_variables`, `check_values`, the path of `${var.NAME.path}`), `openartifact/graph/nodes/set.yaml`, `openartifact/graph/validators.py`, `openartifact/graph/preflight.py` (`check_edit_fields`), `openartifact/static/js/editor/edit-fields-model.js`, `edit-fields-panel.js`, `tests/test_edit_fields_modes.py`, `tests/js/edit-fields-model.test.mjs`, `tests/test_handbook_examples_edit_fields.py`  
**Affected chapters:** [execution nodes](../../guides/execution-nodes.md), [handbook: Edit Fields in three modes](../../handbook/edit-fields.md), [UI catalog](../../guides/ui-catalog.md)

This extends [ADR-039](039-edit-fields-switch-rules-and-run-limits.md) (the Edit Fields node) and builds on the run context of
[ADR-033](033-run-context.md) and the files of a node ([ADR-119](119-files-of-an-execution-and-input-files-for-the-code-node.md)). No
existing ADR is changed by this one; the notes they need are recorded separately.

## 1. Context

The node had one input: lines of `name = value`, all values text unless `value_types` was `detect` for the whole node. People bring
whole JSON documents and long texts into a run, and the variables of a run are small: all of them together may hold 32 KiB
(`VARS_LIMIT_BYTES`), one node sets at most 100 (`MAX_VARS`), and the run context holds 64 KiB, dropping the `data` and then the output
of older nodes when it is full. Text elsewhere in the application is accepted up to 100,000 characters (`BODY_MAX_LENGTH`).

## 2. Decision

**Three modes, one per node** (`mode`; a node stored without one is a Mapping node and behaves exactly as before):

- **Mapping**: `fields`, one `name = value` per line, as before.
- **JSON**: `json`, one JSON object. Every key of the top level is a variable; nested objects and lists stay objects and lists, read as
  `${var.config.key}` (a path after the name of a variable is new and reads into any variable that is an object or a list). A top-level key
  that is not a variable name, a key written twice and a JSON that is not an object are errors that name the key and its path
  (`$.MyField`); nothing is renamed. References in **text values** are filled in after the JSON is read, so the result is valid JSON
  whatever they hold; keys are not filled in. The editor checks the text as it is typed and shows the line and the column.
- **Markdown**: `markdown_name` and `markdown`, one text that is one variable with the chosen name; its references are filled in. The field
  is text only, with the copy and expand buttons of other long texts. Nothing is rendered.

**The size rule.** The fields of the JSON and Markdown modes take up to `BODY_MAX_LENGTH` characters, like every other text.

**Content that does not fit the variables is a file, never a failure for its size.** One function decides, `fits_variables(current, new)`: the
node sets at most `MAX_VARS` variables, and the variables of the run with the new ones over them are at most `VARS_LIMIT_BYTES` as compact
JSON in UTF-8 (the count `set_vars` makes). When it holds, the content is the variables. When it does not, **no variable is set** and the
content is the file `text.md` (Markdown, the text with its references filled in) or `json.json` (JSON, the whole document with its references
filled in) of the node, read by `${node:NAME.file:text.md}` / `${node:NAME.file:json.json}` (ADR-119). The step says so in a note that
names the reference, and shows the name, size and checksum of the file in its `detail`. A text that would be longer than one file may be
(1 MiB by default) fails with a reason that says so; nesting deeper than a variable may be (3 levels) is an error whatever the size.

**`data`.** Every variable of a JSON or Markdown node is also `data.NAME` of the node, while the values together are at most
`DATA_COPY_LIMIT_BYTES` (8 KiB); above that only the variables hold them and the note says so. Measured with five earlier nodes of 6 KiB each (4 KiB of output, 2 KiB of data) and one value in the variables: a value of 16 KiB leaves
the context at 47.9 KiB and 54.3 KiB after the next node; with a copy in `data` it is 63.9 KiB, and the next node costs the earlier nodes their
output. At 24 KiB the copy takes the context to 64.1 KiB, and at 31 KiB the copy is itself dropped at the next node. Without a copy a value of
31 KiB already makes 65.2 KiB, because the variables and the result of the last node are never dropped. So a copy is made only while it is small.
A Mapping node keeps its `data` (`fields`, the list
of names), because a node that runs as before changes nothing.

**Where it sits.** One manifest (`set.yaml`) with the settings `mode`, `fields`, `json`, `markdown_name`, `markdown`, `value_types`; a setting of
another mode is shown only for its mode (`shown_when`) and stays stored when the mode changes. The node window has the two registers of the
If node: *Fields* (the mode and its input) and *Settings*. The check before publishing knows the names each mode sets and refuses a JSON or
Markdown node whose text the run would refuse. The assistant needs no change: it reads and writes settings by key, checked as the editor checks
them.

## 3. Consequences

- A value that was a file in one run and fits in the next leaves the file of the earlier run in place until the execution ends (a loop).
  The node's step names the file it made; a later node that reads it reads the latest one the node made.
- `${var.NAME.path}` is a general addition of the reference language, not only for this node.
- The notes for [ADR-033](033-run-context.md) (what `data` holds for this node and the file) and [ADR-034](034-branching-nodes-and-reference-suggestions.md)
  are to be recorded in those ADRs.
- The Mapping mode with a type for each field is the next stage of the same change.
