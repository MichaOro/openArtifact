# ADR-140: Edit Fields has three modes, and content that does not fit the variables is a file

**Status:** Accepted  
**Date:** 2026-12-05  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** —  
**Amended by:** —  
**Implemented in:** `openartifact/engine/fields.py` (`run_set`, `parse_json_fields`, `variable_names`), `openartifact/engine/context.py` (`fits_variables`, `check_values`, the path of `${var.NAME.path}`), `openartifact/graph/nodes/set.yaml`, `openartifact/graph/validators.py`, `openartifact/graph/preflight.py` (`check_edit_fields`), `openartifact/static/js/editor/edit-fields-model.js`, `edit-fields-panel.js`, `tests/test_edit_fields_modes.py`, `tests/js/edit-fields-model.test.mjs`, `tests/test_handbook_examples_edit_fields.py`; since 2026-12-06 also `engine/fields.py` (`parse_typed_fields`, `FIELD_TYPES`), `components/field-rows.js` and `tests/e2e/test_edit_fields_modes.py`  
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
of names) for now (see the update of 2026-12-06).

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
- The Mapping mode with a type for each field is the next stage of the same change (see the update of 2026-12-06 below).

## Update (2026-12-06): a type for each field, and `data.NAME` in the Mapping mode

**The row format.** A row of `fields` is `name = value` as before or `name: type = value` with one of `string`, `number`, `boolean`, `json`. The colon is looked
for left of the first `=` only (a value may hold any colon), the name may keep its `var.` prefix, and the type is read without regard to case. The
stored setting stays one text (`stored_in: config`, type `lines`, `max_length` 20000): nothing in the storage, the assistant's tools, the check before
publishing or the import changes, and a node made earlier is read exactly as before. The other forms were weighed and left: a second setting with the types
(two lists that must stay in step), or a list of objects instead of the text (a migration of every stored node and a second truth for the assistant).

**The rules.** A row with a type is stored as that type and ignores `value_types`; a row without one follows `value_types` as before, so
the node setting remains the choice for old rows. The window has no entry for "no type": a row stored without one shows the type the setting makes of its value (String for `text`; with `detect` Number, Boolean or JSON for a value that parses so, else String; a value with a `${...}` reference shows String, since it is known only in the run) and keeps no type until the user chooses one, so a row nobody changed is written back as it was and a stored node never changes its meaning. The setting *Value types* stays, for those rows. After the references of the value are filled in
(one pass, as always): `string` is the text as it is; `number` must be a finite JSON number (`1e999`, `NaN` and `true` are not); `boolean` must be `true` or
`false` in any case; `json` must be valid JSON of any kind (`NaN` and `Infinity` are not). Anything else fails the step with `invalid_input` and the
message `Field 'NAME' (TYPE): 'VALUE' is not ...`, where the value is cut at 40 characters. A secret is still no source (it is refused when the text is
saved), so the value in a message is plain data like every variable; the message names the first row that does not fit and nothing is set. An unknown type
is refused when the text is saved, with the line (`Line 2: 'text' is not a type (string, number, boolean or json)`).

**`data.NAME` in every mode.** A Mapping node leaves its values as `data.NAME`, as the JSON and Markdown modes do, under the same cap of
`DATA_COPY_LIMIT_BYTES` (8 KiB together; above it `data` is empty and the note of the step says so). The earlier `data == {"fields": [names]}` is gone: the editor
never offered `data.fields` (it offered the names as `var.NAME` only) and no reference in the manual or the guides reads it; the names are the keys of `data` now.
A Mapping field called `files` would be `data.files`; the files of a node are read from `result["files"]` and not from `data`, so the two do not meet. The editor offers
`${node.NAME.data.name}` for the names a Mapping node sets.

**The window.** The Mapping mode of the first register is a list of rows (`components/field-rows.js`, over the pure rows of `editor/edit-fields-model.js`),
not the text field: a handle, the name, a native select of the type (`String`, `Number`, `Boolean`, `JSON`), the value with the `${...}` suggestions
(no secrets) and a bin, then *Add field*. The row styles and the column plan are those of the list of fields of an Output (`schema-fields.js`); the rows are not that
component because it carries a description, "required" and the types of an answer format, which an Edit Fields row does not have. A row that is not a line (no name,
no value) is dropped; a name that is not a variable name, a name twice and an unknown type are said under the rows as they are typed, and the server's answer is shown
there too when *Done* is refused. *Done* writes the lines only when they differ from the stored text in the form the rows give them.

## Update (2026-12-06): the length of the Mapping text

The setting `fields` has the standard length of a content text, 100,000 characters, like `json` and `markdown` ([ADR-142](142-one-standard-length-for-content-strings-and-long-values-are-files.md)); the 20000 above was the default of the type `lines`. The rule that content that does not fit the variables is a file is the one ADR-142 applies to the answer of an agent and to the outputs of an action.

## Update (2026-12-12): the Mapping mode leaves a long field in a file, and `data` holds every set of variables

A Mapping node whose values do not fit the variables of the run (32 KiB) leaves them as the file `json.json` of the node and sets no variable, as the JSON mode does; it used to fail. The values are also the node's `data` while they are at most 32 KiB together (`DATA_COPY_LIMIT_BYTES`; it was 8 KiB): the context sheds the data of older nodes when it is full and a reference reads it whole from the step ([ADR-142](142-one-standard-length-for-content-strings-and-long-values-are-files.md), second pass).
