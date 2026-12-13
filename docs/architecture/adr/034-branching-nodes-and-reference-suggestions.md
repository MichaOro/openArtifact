# ADR-034: Branching nodes and reference suggestions

**Status:** Accepted  
**Date:** 2026-11-22  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-021](021-execution-nodes-as-executors.md), [ADR-022](022-node-settings-as-json-config.md)  
**Amended by:** [ADR-039](039-edit-fields-switch-rules-and-run-limits.md), [ADR-167](167-the-switch-routes-by-a-list-of-rules-with-named-outputs-and-a-fallback.md) (the Switch)  
**Implemented in:** migration 0029 (kind check gains `if`, `switch`); `engine/branching.py`, `engine/executors.py`, `engine/results.py` (`NodeResult.port`), `engine/runner.py` (`_run_action`), `graph/node_types.py` (`IfType`, `SwitchType`, `Setting.group`, `Setting.references`, `sets_variables`), `graph/rules.py` (`Endpoint.config`), `graph/repository.py`; `static/js/editor/node-types.js`, `reference-completion.js`, `reference-suggest.js`, `setting-controls.js`, `inspector.js`  
**Affected chapters:** [05.06](../arc42/05-building-block-view/05.06-execution-engine-internals.md), [05.07](../arc42/05-building-block-view/05.07-frontend-dialogs-tabs-and-flow-viewer.md), [06.06](../arc42/06-runtime-view/06.06-start-of-an-execution.md), [12](../arc42/12-glossary.md); guides [execution nodes](../../guides/execution-nodes.md), [extending](../../guides/extending.md), [concepts](../../guides/concepts.md), [security](../../guides/security.md)

## 1. Title

Two nodes that choose the way on (If, Switch), suggestions while typing a reference, and declared variables.

## 2. Context

The run context (ADR-033) made values available to later nodes, but the way through an action definition was still
decided by pass or fail alone. Branching on a value needs nodes that read the context and leave by a port of their
own choice, without turning the editor into a scripting language.

## 3. Decision

- **Two kinds, no language.** `if` (outputs `yes`, `no`, `else`) and `switch` (`case_1` ... `case_6`, `else`), in action
  definitions, addable, chained, input `in`. Fixed, documented comparison rules in `engine/branching.py`: text compared
  as text (trimmed), numbers parsed strictly (`[+-]digits[.digits][e[+-]digits]`) for the numeric operators and for
  `equals` when both sides are numbers, booleans only `true` / `false`, empty is `""`, `null`, `[]`, `{}`;
  case-sensitive unless switched off. No regular expressions, no expressions, no loops.
- **`else` means: could not be decided.** An unresolvable reference, a side that is not a number or a boolean where one is
  required, or no condition at all sends the If node to `else` with outcome `fail` and a reason that names the
  reference. A Switch that simply matches no case leaves by `else` with outcome `pass`; an unresolvable value is the same
  error as in the If node. A dead end after any port fails the action like everywhere else. These nodes have no
  `on_failure` setting: there is nothing to fail open.
- **Executors choose their port.** `NodeResult.port` (optional) names the output; without it the engine decides by
  `by_outcome` as before (Code, HTTP, timer unchanged). The step records the port, so the flow replay (ADR-027) follows
  `yes` / `no` / `else` / `case_n` with no change of its own.
- **Settings stay flat.** The conditions are ordinary config settings (`left_1`, `operator_1`, `right_1` ... five rows,
  unused rows are empty); `Setting.group` only tells the inspector to show the three fields of a row together. A
  repeating-group control was not built: five fixed rows cost no new machinery. The Switch cases are `case_1` ...
  `case_6`; a case without a value is unused: its output is hidden in the editor, the connection rules refuse an edge from
  it (`Endpoint.config`), and emptying a case deletes its edge.
- **Context is the only source.** Both nodes read references through the existing resolver. `${secret:NAME}` in a
  condition is refused when it is saved: a branch could reveal a secret value bit by bit. Saving returns `warnings` for
  unknown or ambiguous node names, as for HTTP nodes.
- **Recording.** If: `data = {"condition": true|false|null, "rows": [{"left", "operator", "right", "result"}]}`; Switch:
  `{"value", "matched": "case_2"|null}`; resolved values cut at 200 characters. They come from the masked context.
- **Suggestions.** `Setting.references` (`context` or `all`) tells the editor which text settings take references; typing
  `${` (or Ctrl+Space inside one) opens a list of node results, declared variables and, where allowed, secret names
  (`GET /api/secrets`, names only). Pure logic in `reference-completion.js`, popup in `reference-suggest.js`
  (listbox with `aria-activedescendant`, live count). Hints only: nothing is validated in the browser. The Code text is
  never interpolated and gets no suggestions.
- **Declared variables.** Code setting `sets_variables` (one name per line). A convention, not a type system: when it is
  not empty and the node passed, the reason of the step notes `undeclared variable 'x'` / `declared variable 'y' was not
  set`; the node does not fail.

## 4. Consequences

- A new migration for the kind check only. Old snapshots are unaffected (no new fields on steps).
- The node-types description grows by `group` and `references`; the old keys keep their meaning.
- Repeating rows are limited to five; more conditions mean a second If node. Regular expressions, loops and resuming a
  run are not part of this decision.

## Addendum (2026-12-03): a standalone comparison module (card #449)

`engine/conditions.py` is a new, self-contained module for the rebuilt If node (card #445, built in card #450); it is
**not used by the If or Switch node yet**, and `engine/branching.py` is unchanged. Decisions:

- **Tree.** A group `{type: group, mode: all|any, items}` holds groups and conditions `{type: condition, value_type:
  string|number|boolean|datetime, operator, left, right}`. `parse_tree` checks a raw value and names the path of the first
  problem (`items[2].items[0]: ...`). An empty group is an error.
- **The type is the conversion.** The texts are already resolved (the module renders no references and does no I/O).
  A text that does not fit the type is a `ValueConversionError` and, in the result, the `error` of that condition; the
  tree then has no result (`passed` is `None`), never a quiet `false`.
- **Numbers** are `Decimal`. The decimal separator (`.` or `,`) is a parameter of the call; the other character in a number
  is an error (no thousands separator). **Dates** are compared as written (wall clock): a `Z` or `+hh:mm` is checked but not
  converted; a plain date is 00:00:00; a whole number is an epoch in **seconds** read as UTC, milliseconds are an error.
  **Booleans** are `true` / `false` in any case. **Strings** are trimmed; `case_sensitive` is a parameter and applies to
  strings only.
- **Limits** (protection, reported clearly): depth 10, 200 conditions, 500 characters per text. The editor warns from depth 4.
- **Result for the trace.** Every condition is evaluated (no short circuit) and reported with its path, shortened texts
  (200 characters), result and error; `operators_by_type()` lists the operators per type for the editor and the handbook.

## Addendum 2 (2026-12-03): the If node on the condition tree, Pass / Not pass, no Else, no old format (card #450)

The If node uses the module of the first addendum and replaces the five rows of the decision above. The **Switch is unchanged** (its own operator list; it
may move to the module later). Decisions:

- **The setting.** `conditions` is a setting of its own type (`conditions`, stored in the node's `config`): the tree as the JSON object it is, with
  the default of one group `all` holding one empty `string` condition. A write is checked by `parse_tree` (the error names the path) and by the rules of
  every text of a condition (no `${secret:...}`, no token in plain text). `case_sensitive` stays a setting of the node. The description of the
  setting carries the operators of each type and the limits of the module, so an editor draws from it.
- **Ports.** `pass` (*Pass*), `not_pass` (*Not pass*), and `fail` (*On Fail*, there only with *If the node fails* = *Error output*, like the Code node).
  No `yes`, `no` or `else`, no alias. *Not pass* is an ordinary result; `fail` is an error of the node. *If the node fails* offers *Stop the run* (the
  default) and *Error output*; there is no *Continue* and no *Retry on fail*.
- **Evaluation** (`evaluate_if`). The `left` and `right` of every condition are resolved with `RunView.render` first (`${node...}`, `${var...}`,
  `${card...}`, `${now}`; the right side of an operator that ignores it is not resolved), then `evaluate_tree` runs with `RunView.decimal_separator` (frozen
  with the run, card #454) and `case_sensitive`. The result is the port `pass` or `not_pass`, the output text the same word, and the data `condition`
  plus `conditions`, the evaluation of each one (`TreeResult.to_data()`). A value that cannot be converted, a reference that cannot be resolved and a tree
  that is not valid are an **error of the node**: outcome `fail`, error kind `invalid_input`, the reason with the path of the condition, port `fail`,
  which the engine routes by *If the node fails*.
- **No old format.** An If with one of the old keys (`combine`, `left_N`, `operator_N`, `right_N`) is refused by the check before publishing
  (*old If format is no longer supported: set the conditions again*) and by the run (the same words, outcome `fail`). The keys are *former settings* of
  the kind: kept as stored, never written again, and cleared when the `conditions` are saved. There is no migration of the stored data and no change of
  frozen versions (the live database had no If node). The connections at `yes`, `no` and `else` do not carry over.
- **The check before publishing** also looks into the tree: an invalid tree is an error with its path (the limits of the module among them), a secret in a
  text an error, an empty left value a **warning**, and the references of every `left` and `right` are checked like those of any other text. A deep
  nesting is no finding (only the interface asks from depth 4, card #451).
- **The interface.** The caption of the card is the first condition and `(+N)` for the others. The setting is a line (the same words) and the button
  *Edit conditions*, which opens the **Conditions** dialog (card #451; since card #456 the If has no inspector and the dialog is the first register of the node window, [ADR-053](053-canonical-node-configuration.md) addendum of 2026-12-03): the shared rule builder with expression rows (value, *Type* and *Operator* as two
  native selects, the value to compare with, none for an operator without one), groups *All* / *Any* nested as you like, the node's *Case sensitive* beside
  the tree, active only while a String condition exists. The dialog asks "Are you sure?" before it adds a group from depth 4 (a hint, no ban); the server's
  limits (depth 10, 200 conditions) are only shown. The types and operators are the server's (`value_types` of the setting). An empty value is a warning on
  its row as it is typed, a refusal of the server is shown on the row its path names. *Done* saves, *Cancel* and Escape do not. The JSON of the tree is no
  input any more.
- **The assistant** adds and changes If nodes through `add_node` / `update_node`; their descriptions give the format of the tree, the operators of each
  type (read from the module) and the ports.

## Addendum 3 (2026-12-03): the types Array and Object (card #453)

The comparison module gets two more types, `array` and `object`; the tree, the node, the check before publishing and the dialog need no new code path
(they take the types and operators from `operators_by_type()`). **Regex stays out** (it needs a dependency; a later card). Decisions:

- **The value is JSON text.** The texts of the context are text, so the left value of an Array or Object condition is parsed with `json.loads`
  (`parse_float=Decimal`, so numbers are as exact as under Number; `NaN` and `Infinity` are refused). No expression is evaluated.
- **Error, never a quiet false.** Text that is not JSON, JSON of the other type (including `null`), an **empty text** (also under *is empty*: an empty
  text is no empty array, `[]` is), nesting deeper than 20 levels (`MAX_JSON_DEPTH`; a `RecursionError` of the parser is the same error) and a text longer
  than 1,000,000 characters (`MAX_JSON_LENGTH`) are a `ValueConversionError` that names the side and what was found. So the node fails the way a
  non-number under Number does.
- **Array.** `contains` / `not contains`: the right text is read as JSON first, and as the plain text itself when it is not JSON (a syntax error only;
  too deep or too long is still an error). An element must **equal** the value (`_same`): numbers by value, `true` is not `1`, lists by order, objects by
  keys. `length equals | greater than | less than`: a whole number `[+-]digits`. `is empty` / `is not empty`: no element / some element.
- **Object.** `has key` / `does not have key`: a path of keys joined by `.`; in a list a segment is an index (`0|[1-9][0-9]*`, no sign). A key with the
  value `null` exists; a path through a scalar does not exist (false, not an error). A key that contains a dot cannot be addressed (documented). An empty
  path or segment is an error. `is empty` / `is not empty`: no key / some key.
- **Not touched by the run's settings.** `case_sensitive` and the decimal separator do not apply to these types.
- **Interface.** The dialog shows the types and operators from the server; only the labels (`editor.conditions.type.*`, `.operator.*`) and a hint per
  type (`editor.conditions.hint.array` / `.object`) are added. The assistant's tool descriptions list the types, the operators from the module and these rules.

