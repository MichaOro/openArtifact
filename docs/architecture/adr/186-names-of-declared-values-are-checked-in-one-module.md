# ADR-186: Names of declared values are checked in one module

**Status:** Accepted  
**Date:** 2026-12-15  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-037](037-agent-harness.md) (the rule of the name of an agent's input), [ADR-080](080-hand-over-tool.md) (the rule of a field name), [ADR-185](185-a-code-node-declares-its-input-values-and-its-output-values-and-files.md) (the rule of the name and of the variable of an output value)  
**Amended by:** —  
**Implemented in:** `validation/names.py` (profiles, `validate`, `check`, `pattern`, `profiles_json`), `graph/field_schema.py`, `graph/node_types.py` (`mapping`), `agents/schemas.py`, `agents/render.py`, `engine/context.py` (`${input.NAME}`), `api/agents.py`, `i18n/web.py` and `templates/base_bare.html` (the block `name-rules`), `static/js/validation/names.js` and its readers in `static/js`; guard and tests in `tests/test_name_rules.py`  
**Affected chapters:** arc42 [8.12 names of declared values](../arc42/08-cross-cutting-concepts/08.12-names-of-declared-values.md), [9 decisions](../arc42/09-architecture-decisions.md), guide [extending](../../guides/extending.md), handbook [inputs and outputs of an action](../../handbook/actions-inputs-outputs.md), [declared values of a Code node](../../handbook/code-node-declared-values.md)

## 1. Title

Where is the rule for the name of a declared value kept, and what is it?

## 2. Context

A user names the values an action, a pipeline, an agent or a Code node declares: an input, an output, a field of an answer format or of a Hand Over Tool, the variable of the code of a Code node. The rule was a lowercase pattern (`[a-z][a-z0-9_]{0,31}`) written out again in about twelve places of the server and the editor (the field schema, the mapping of an action, the inputs of an agent, the prompt placeholders, the reference grammar, four editor models), and one more for the Code node's variable. A name such as `itCount` failed, and a change of the rule meant finding every copy; a copy that was missed let the editor accept what the server refused or the reverse.

## 3. Decision

**One module says what such a name is:** `openartifact/validation/names.py`. It holds named **profiles** (a small registry, `PROFILES`):

| Profile | Rule | Used for |
|---------|------|----------|
| `data_name` | ASCII: a letter of either case or `_` first, then letters, digits and `_`; at most 32 characters (`DATA_NAME_MAX`) | the names of fields of every `fields` setting (inputs and outputs of an action and of a pipeline's Trigger and Output, the fields of an answer format and of a Hand Over Tool, the input and output values of a Code node), the names of the inputs of an agent, the names of an action node's `mapping`, and `${input.NAME}` |
| `python_variable` | as `data_name`, at most 64 characters (`PYTHON_VARIABLE_MAX`), and not a keyword of the language, not `context` or `result`, not starting with `__` | the variable of the code a Code node's output value is read from |

`validate(profile, value)` gives the reason as a sentence that names the value and states the rule, or `None`; `check(profile, value)` raises `InvalidNameError` (a `ValueError`); `pattern(profile)` gives the shape as regular expression source for a grammar of references. **No place writes a pattern for such a name**: `tests/test_name_rules.py` fails when a place that names a declared value does. A new kind of name gets a profile there.

A name is **ASCII only** (a letter with an accent or of another script is refused: a reference, a script and a file name must not depend on a locale), and no other character is ever allowed: `%`, `$`, `-`, a blank and `.` break a reference, a script or a path. Case is kept and is meaningful: `itCount` and `itcount` are two names, and nothing lower-cases a name.

**The editor reads the same rule.** Every page carries the profiles in one data block (`<script type="application/json" id="name-rules">`, from `profiles_json()`, like the sizes of ADR-178); `static/js/validation/names.js` is the only reader (`validateName`, `isName`, `namePattern`, `nameMax`). The built-in default of that module serves a page without the block and the unit tests; `tests/test_name_rules.py` fails when it differs from the server's profiles. The texts of a refusal are generic (en and de), no text names a feature.

**What stays outside, on purpose**, because it names something that reaches a shell, a file system, SQL, a header or a URL, is a key of the application and not a name the user chose, or is kept by its own rule: names of secrets and environment variables (`credentials/refs.py`), file names and paths (`runtime/file_paths.py`), slugs, tag names, the keys of node kinds, settings and manifests, API token shapes, the names of tools and of the parameters a model sees (`agents/tool_config.py`), the fields of a card (`${card.NAME}`, `artifact_fields/rules.py`), the variables a node reports (`${var.NAME}`, `engine/fields.py`, `rules/catalog.py`, lowercase, 64 characters), the keys of forms and workspace names.

## 4. Consequences

- A name valid before stays valid (the lowercase names are a subset), so no stored configuration changes and there is no migration. A name that was refused (`itCount`) is accepted; every place that reads a name (the reference `${(Counter).data.itCount}`, `${input.itCount}`, the keys of `context.json`, the data of a result) keeps the case.
- The rule changes at one point: a profile of `names.py` (and the default of `names.js`, held equal by a test).
- The names of the variables of a node (`${var.NAME}`) and of the fields of a card remain lowercase and are a separate rule; whether they follow the same profile is a decision for later, with the guard rules that read them.
- A name in a script is read as written: a script that sets `itCount` and one that sets `itcount` are two values.
