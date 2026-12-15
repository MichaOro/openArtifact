# ADR-185: A Code node declares its input values and its output values and files

**Status:** Accepted  
**Date:** 2026-12-15  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-118](118-code-node-python-without-commands.md) (the script's `context` gets the key `values`, the node gets three optional settings), [ADR-119](119-files-of-an-execution-and-input-files-for-the-code-node.md) (a file a node returns may be declared and required)  
**Amended by:** —  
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
