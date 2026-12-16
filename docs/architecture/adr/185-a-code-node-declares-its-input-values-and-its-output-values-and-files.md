# ADR-185: A Code node declares its input values and its output values and files

**Status:** Accepted  
**Date:** 2026-12-15  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-118](118-code-node-python-without-commands.md) (the script's `context` gets the key `values`, the node gets three optional settings), [ADR-119](119-files-of-an-execution-and-input-files-for-the-code-node.md) (a file a node returns may be declared and required)  
**Amended by:** [ADR-186](186-names-of-declared-values-are-checked-in-one-module.md) (the rule of a name); update of 2026-12-15 below, unreleased  
**Implemented in:** `engine/script_values.py`, `engine/executors.py` (`_script`), `graph/nodes/script.yaml` (`input_values`, `output_values`, `output_files`, `data_fields`), `graph/field_schema.py` (`value_problem`, `required_default`), `graph/manifest.py` and `graph/node_types.py` (`field_start_required`, `data_fields.files`), `runtime/file_paths.py` (`parse_output_lines`), `graph/validators.py` (`output_files`); in the editor `editor/reference-completion.js` (`declaredFilesOf`), `editor/mapping-validity-model.js`, `components/schema-fields.js` (`startRequired`); no migration  
**Affected chapters:** guide [execution nodes](../../guides/execution-nodes.md), handbook [declared values and files](../../handbook/code-node-declared-values.md), arc42 [05.03 backend components](../arc42/05-building-block-view/05.03-backend-components.md)

## 1. Title

How does a Code node say what it takes in and what it hands back, so that the Mapping tab can draw it and a missing value fails with its name?

## 2. Context

A Code node reads the run through `context` and returns `result = {"output", "data", "files"}` ([ADR-118](118-code-node-python-without-commands.md)). The application does not know which keys of
`data` or which files a script will return, nor which values of the run it reads: the Mapping tab could draw no line from or to the node, a reference to `data.x` was never checked (`unchecked`), and
a script that forgot a value failed in the next node, far from the cause. The code is not parsed for references: that is unreliable and is not done.

## 3. Decision

The node gets three optional settings, all in the node's `config` (no migration), all declared by the person and never found in the code:

- **Input values** (`input_values`, the existing setting type `fields` with a `value` text, as the *Output* of an action): rows of `name`, `type` (text, number, true or false, list of texts) and `value`, a text with
  references. The application works out each value before the job starts, like every setting, and reads it as its type (`field_schema.coerce`); an empty value is `""` for a text and `null` otherwise. The script reads
  `context["values"]["name"]`, typed. A value that does not fit fails the node (`invalid_input`) with the name and the value, and the job does not start. `context["inputs"]` stays the inputs of the action.
- **Output values** (`output_values`, `fields` without a `value`): `name`, `type`, `required` (required unless it says otherwise; the editor starts a new row required, `field_start_required`). After the run each is read from
  `result["data"][name]`; a required one that is missing or `null` fails the node (`result_invalid`) with `Output value "count" is declared but the code did not set it in result["data"]`; one that does not fit its
  type fails with its name and what the code set; an optional one that is missing is `null` in `data`. Undeclared keys are not touched, and the limit of `data` is not changed.
- **Output files** (`output_files`, `lines`): one path a line, a `?` at the end for an optional file, the path rules of [ADR-119](119-files-of-an-execution-and-input-files-for-the-code-node.md). A required file the code did not return in
  `result["files"]` fails the node with `Output file "report.md" is declared but the code did not return it in result["files"]`.

**Where the values travel.** `RunView.context_file()` is the text of `context.json`, built for the job; `with_values` adds `values` to that text. The values are therefore **not** in the run context and the limit of the run context
([ADR-174](174-a-reference-to-the-output-of-a-node-is-the-whole-output.md)) does not touch them: each value may be a content text (100,000 characters, `BODY_MAX_LENGTH`), all values of a node together at most 3 MiB as JSON
(the request to the runner may be 32 MiB). Nothing about the runner protocol changes: it carries the same `context_json`.

**The editor.** The kind says where its declarations are (`data_fields: {setting: output_values, files: output_files}`, the mechanism of the Hand Over Tool's document, [ADR-080](080-hand-over-tool.md)). The suggestions and the explorer offer each declared
output value as `data.NAME` (with its type and description) and each declared file as `file:PATH`; the Mapping tab draws a line from them, and an Input value is a place for a reference like the Output of an action (a line drawn to it stores the
usual reference text in `value`). A reference typed in a text is drawn as the same line. Once a node declares output values (or files), a reference to a key (a file) it does not declare does not fit (`output_missing`, `node_no_files`), as a
Trigger input that is gone does; a node that declares nothing keeps its free data and files (`unchecked`).

## 4. Consequences

- All existing Code nodes behave as before: no setting, no `values` key in `context.json`, no check.
- The declared types are those of `field_schema`: text, number, true or false, list of texts (and choice for an output). There is no type for a JSON object; a list of texts is parsed from a JSON list or lines. A value of another shape is a text that the code parses.
- A name of an output value is lowercase letters, digits and `_` (at most 32), 30 at most: a key such as `firstName` cannot be declared (it still works undeclared).
- After a node declares output values, the Mapping tab marks a reference to an undeclared key as not fitting although the key still works at run time. This is the price of telling a renamed value from a free one; it is a mark, never a block.
- The check before publishing still cannot tell a missing key (the data of a Code node is free, `_FREE_DATA_KINDS`); a missing declared value is told at run time, with its name.
- Names of values and files are declared in two places (the settings and the code); the run says when they differ, the editor does not parse the code.

## Update (2026-12-15): variables of the code, rows for the output files, rows for the input files

ADR-185 is not released (0.8.0): the shape of the output settings changes here; only what older versions stored stays valid.

- **Output values read from variables.** A row of `output_values` has an optional `variable` beside `name`: a plain name of the script (`^[A-Za-z_][A-Za-z0-9_]{0,63}$`, not `context`, not `result`, not starting with `__`). After the run the host of the script
  (`runtime/script_host.py`, the only code that sees the namespace) reads exactly the top-level names the node declares and puts each into `result["data"][name]`. The pairs `[variable, name]` travel in `context.json` under the key
  `__output_variables__` (`script_values.with_values`), which the host takes out before the script sees `context`: the runner protocol and the request are unchanged, and a host of an older image simply does not read the variables (the
  required-value check then names both). A row without a variable is read from the variable of its name; a row with only a variable is named like it (`field_schema.normalise` fills the name, which must then be a valid name). **What the code sets in
  `result["data"][name]` itself (not `null`) wins over the variable.** A code that sets no `result` at all hands back its variables. A value that is no plain JSON (text, finite number, true or false, none, list or tuple, object with text keys) fails the node as
  `result_invalid` with `Output value "n": the variable "v" is of type set, ...`. A required row with a variable that is set neither as variable nor in `data` fails with `Output value "it_count": the code sets neither the variable "iteration" nor
  result["data"]["it_count"]`; a row without a variable keeps the message of the first version. The type and required checks are unchanged. The name rule was lowercase at first; **it is relaxed since [ADR-186](186-names-of-declared-values-are-checked-in-one-module.md)** (2026-12-15, same day): letters of either case, digits and `_`, first a letter or `_`, so `itCount` is a name, and the variable must also not be a keyword of the language. The rule lives in `validation/names.py`.
- **Output files are rows.** `output_files` is a `fields` setting of the shape `files` (`field_shape: files` in the manifest): rows `{path, name, required}`, `name` empty meaning the path, `required` on unless it says otherwise (`runtime/file_paths.py`
  `output_rows`, `normalise_output_rows`). The text of lines of the first version (`report.md`, `notes.txt?`) is still read everywhere (`output_rows` takes either form; a save writes rows). **A name that differs from the path is built**: after the run
  `check_declared` keeps the returned file under the name (the files of the result and the listing `data["files"]`), so `${node:Counter.file:NAME}` resolves; a name that meets another returned file fails the node and says so (rename at the application, the
  file store is untouched). Paths and names follow the path rules of ADR-119 and are distinct (no two rows with one path or one name).
- **Input files are rows in the editor, nothing else.** `input_files` stays a `lines` setting with the stored text `name = reference` (a bare reference stays valid); `presentation: pairs` in the manifest makes the editor show it as rows `Name | Value`
  (`editor/setting-controls.js` `PairsControl` over `components/column-rows.js` and the pure `column-rows-model.js`). The Mapping tab still reads the text: its place for the input files adds a line, which the rows then show.
- **The editor.** `ColumnRows` is the row component (the grid and styles of the field lists); `SchemaFields` gets the optional column `variable` (`field_variable: true`), heads *Variable in the code* and *Name in the mapping*. The Mapping tab offers an
  output value or file under its name (`declaredOutputsOf`, `declaredFilesOf`, `dataFieldsOf`), the older text of files parsed as rows.

Consequences: no migration; a stored Code node with the text form of the output files runs unchanged. An older runner image does not read variables (a rebuild of the runner image is needed for them). Implemented in additionally: `graph/field_schema.py`
(`variable`), `graph/node_types.py` and `graph/manifest.py` (`field_variable`, `field_shape`, `presentation`), `runtime/file_paths.py`, `runtime/script_host.py`.


## Update (2026-12-15): a list of objects as an input value, the type `data`

Problem: an Input value `files` of type List with the value `${(List).data.files}` failed with `'files' must be a list of texts` when the list held objects, though a list of objects is the normal result of a Workbench List, a Split List, a Code node or an HTTP node (`engine/lists.py`: an entry is a text, a number, true, false, an object or a list, never null).

- **Decision: a new type, `list` is not widened.** `field_schema` `list` is shared by the answer format and the Hand Over Tool of an agent (`json_schema` tells the model an array of texts of at most 50 entries), the inputs and outputs of actions and pipelines (`context.py`) and the Trigger; widening it would change what a model is told and what those consumers may rely on. The type `data` ("List or object") is added in one place, `field_schema.DATA_TYPE`, and only a setting that says `field_data: true` in its manifest offers it (`types_for`, `describe`, `normalise`); the editor reads the menu from the server (`field_types`), so there is no second list. The two settings that say it are `input_values` and `output_values` of the Code node.
- **What `data` takes.** A text that begins with `[` or `{` is parsed as JSON (a list or an object; not valid JSON is refused with the reason); any other text is one text per line (as `list`). A list may hold texts, numbers, booleans, objects and lists, never null: `Input value "files" does not fit its type (data): 'files': entry 3 is null`. A text entry is at most a content text (100,000 characters; the error names the entry); there is no cap on the number of entries. The 3 MiB of `script_values.MAX_VALUES_JSON_BYTES` stays. A reference to a list or object in `data` arrives typed (a list stays a list, numbers stay numbers): the application renders it as compact JSON and reads it back. A null inside an object is allowed (only an entry of the list may not be null).
- **Output values.** `check_declared` uses the same check (`value_problem`), so a declared output may be `data`; `list` as an output stays a list of texts.
- **Editor.** The type menu shows "List or object" with a short help text as the tooltip. The Mapping tab's type conflicts (`typeConflictOf`) only say what can never be read as a number or true/false, so a list, object or text source into `data` is no conflict; a text source that is not valid JSON is judged by the server when the node runs (as a text into a list has always been).
