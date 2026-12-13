# ADR-140: Edit Fields has three modes, and content that does not fit the variables is a file

**Status:** Accepted  
**Date:** 2026-12-05  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** —  
**Amended by:** —  
**Implemented in:** `openartifact/engine/fields.py` (`run_set`, `parse_json_fields`, `variable_names`), `openartifact/engine/context.py` (`fits_variables`, `check_values`, the path of `${var.NAME.path}`), `openartifact/graph/nodes/set.yaml`, `openartifact/graph/validators.py`, `openartifact/graph/preflight.py` (`check_edit_fields`), `openartifact/static/js/editor/edit-fields-model.js`, `edit-fields-panel.js`, `tests/test_edit_fields_modes.py`, `tests/js/edit-fields-model.test.mjs`, `tests/test_handbook_examples_edit_fields.py`; since 2026-12-06 also `engine/fields.py` (`parse_typed_fields`, `FIELD_TYPES`), `components/field-rows.js` and `tests/e2e/test_edit_fields_modes.py`; since 2026-12-12 also `engine/long_values.py` (`FIELD_PREFIX`, `OWNER`, `spilled_owner`, `read`), `engine/context.py` (`resolve`, `spilled_references`, `spilled_variable_files`, `context_file`), `engine/resume.py` (`carried_files`), `engine/runner.py` (`_variable_files`) and `tests/test_edit_fields_values_transparent.py`  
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

## Update (2026-12-12): every field keeps its variable, and a long value is a file behind its variable (third pass)

**The bug.** The update above (commit de9cd4c6) let a Mapping node with one long field pass, but it set **no variable at all**: all values went into the file `json.json` and the note told the user to read `${node:NAME.file:json.json}`. So `${var.short}` and `${var.body}` broke because one field got long, and a pipeline that read `${var.short}` broke with it. The JSON and the Markdown modes did the same (that is what this ADR decided in section 2).

**The principle (the owner's, binding).** A user maps and reads a *value*. Whether the system carries it inline or in a file is a backend matter; the user never has to choose between mapping the field and "the file in the background". `${var.body}` (or `${node:ID.data.body}`) is the whole value, however long. Low cognitive load: one notation for a short and a long value.

**Decision (this supersedes the paragraph "no variable is set" of section 2, the update of 2026-12-12 above and the Edit Fields row of the second pass of [ADR-142](142-one-standard-length-for-content-strings-and-long-values-are-files.md), in the three modes).**

- **Every field keeps its own variable in every mode.** What fits (`fits_variables`) is the variables and `data`, as before. What does not fit: the values are taken out **longest first and only as many as it takes** until the rest fits; each is a text file of the node (`field_NAME.md` for a text, `field_NAME.json` for any other value, `text.md` for the Markdown text, so `${node:ID.file:text.md}` keeps working), and its variable and its `data.NAME` hold the standard marker of a value left in a file (`{"spilled_to_file": PATH, "characters": N}`, [ADR-142](142-one-standard-length-for-content-strings-and-long-values-are-files.md), [ADR-146](146-a-long-text-is-handed-over-as-text.md)), exactly as the answer format of an agent does. A short field is never touched.
- **The pointer to the node.** A variable belongs to the run, not to a node, so the marker **in the variable** carries one more key, `node`: the id of the node that owns the file (`long_values.marker(path, characters, node)`, `spilled_owner`). The marker in `data` is the plain one (its owner is the entry of the node). This is the simplest robust way: nothing else is stored, nothing is searched, and a variable that is carried over a question needs no second table. A later node that sets the same name replaces the marker (the older file stays until the execution ends, nobody names it).
- **Every reader gets the whole value.** `resolve` reads a variable that is a marker from the file of its owner (`${var.NAME}`, with a path into a list or an object as for any variable: a `.json` file is read back as the value); `spilled_references` also names the files of the `${var...}` references of a setting, so the engine loads them before the node runs (`_view_with_files`), as it does for `${node:ID.data.x}` ([ADR-146](146-a-long-text-is-handed-over-as-text.md)); `RunContext.spilled_files` and `RunView.context_file` put the whole value of a variable into the `context.json` of a Code and a Script node (within `CONTEXT_FILE_RESTORE_LIMIT_BYTES`, [ADR-174](174-a-reference-to-the-output-of-a-node-is-the-whole-output.md) addendum 6; the Code Tool of an agent reads the files its agent node's view holds, so there the marker stays, as for the data of a node). A marker whose file cannot be read is never passed on as the text: the reference fails and names the file.
- **The run context budget.** The variable is a marker of about 100 bytes, so the 32 KiB of the variables and the 64 KiB of the run context are not touched by the length of a value; variables are never shed, and `data` keeps being shed and read whole ([ADR-174](174-a-reference-to-the-output-of-a-node-is-the-whole-output.md), addendum 4).
- **A question and a handover.** The files of an execution end with it, so the block of a question ([ADR-105](105-yes-no-question-resumes-the-pipeline.md)) and of a guard's handover ([ADR-110](110-guard-handover-and-questions-are-not-answered-by-tools.md)) carries the text of the file of every variable it carries (`files`), and the new run keeps it again as a file of the same node (`resume.carried_files`, `Engine._variable_files`). A value that cannot be carried (the block would pass `TOTAL_MAX_BYTES`) refuses the question with the message that names the size.
- **The step.** The note names the fields and their length and never the file (`Note: too long for the variables of the run (32 KiB for all of them): body (100,000 characters). ...`); the details list the files with size and checksum; `data` is the node's values with the markers. `output` stays the whole values (the step cuts it at its own limit, a reference reads it whole). A value longer than one file may be (1 MiB) fails with `The field 'NAME' is N bytes, longer than ...`; a node that keeps no files (the action of a guard) fails with `limit_reached` instead of losing the value (as the Artifact node, [ADR-154](154-the-artifact-node-reads-with-get.md)).
- **What is left of the file.** Only content whose markers do not fit either is the whole content as one file with no variable, as section 2 said: more than 100 values in the JSON mode (a variable for each is what a node may not set), or variables that are already so full that not even a marker fits. The note names `${node:NAME.file:json.json}` then, and only then. The file `json.json` is not written when the markers fit: nothing needs it, and a second copy of every long value would double what the execution keeps.
- **The editor.** The names a node sets, the suggestions of the mapping explorer and the check before publishing are unchanged: they show the variable names. The files `text.md` and `json.json` stay in the list of the files of the kind so that a reference written before still passes the check.

**Consequences and open points.**

- A pipeline that read `${node:ID.file:json.json}` of a JSON or Mapping node with content over 32 KiB finds no such file now (it reads `${var.NAME}`, which is the point). `text.md` of the Markdown mode is still the text.
- Each long value takes space in the files of the execution (50 MiB, 1 MiB a file): a run that sets many texts of 100,000 characters in 4-byte characters meets the limit of the files with a message that names it.
- The Code Tool of an agent (it reads the context through the agent node's view) still sees the marker of a long variable, as it sees the marker of a long data field ([ADR-174](174-a-reference-to-the-output-of-a-node-is-the-whole-output.md), addendum 6).
- A Code node cannot set variables (its `data` is limited to 1 Mi characters, [ADR-142](142-one-standard-length-for-content-strings-and-long-values-are-files.md)); the Execute Command node's `vars` stay bound by the 32 KiB and fail with the message of the handbook.
