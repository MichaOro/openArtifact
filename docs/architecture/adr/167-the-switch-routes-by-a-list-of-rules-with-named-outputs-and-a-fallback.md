# ADR-167: The Switch routes by a list of rules with named outputs and a fallback

**Status:** Accepted  
**Date:** 2026-12-09  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-034](034-branching-nodes-and-reference-suggestions.md) (the Switch no longer compares one value with six cases), [ADR-039](039-edit-fields-switch-rules-and-run-limits.md) (the operator of each case is replaced by the conditions of a rule), [ADR-061](061-what-a-failure-does.md) (the Switch gets the setting *If the node fails*, as the If node has)  
**Amended by:** —  
**Implemented in:** `openartifact/engine/switch_rules.py` (the rules: reading, ids, fallback, moving the connections), `openartifact/engine/branching.py` (`decide_switch`, `evaluate_switch`), `openartifact/engine/runner.py` and `openartifact/engine/flow.py` (an action that ends at the Switch), `openartifact/engine/results.py` (`NodeResult.ends_action`), `openartifact/graph/node_types.py` (setting type `rules`), `openartifact/graph/nodes/switch.yaml`, `openartifact/graph/preflight.py`, `openartifact/graph/repository.py`, `openartifact/assistant/tools_graph_edit.py`, `openartifact/static/js/editor/switch-panel.js`, `openartifact/static/js/editor/switch-model.js`, `openartifact/static/js/editor/view-functions.js`, `openartifact/static/js/tasks/history-step.js`, `openartifact/static/css/rule-builder.css`, `openartifact/i18n/locales/en.json`, `openartifact/i18n/locales/de.json`; no migration  
**Affected chapters:** the handbook page *Switch* (`docs/handbook/node-switch.md`), [execution nodes](../../guides/execution-nodes.md), [glossary](../arc42/12-glossary.md)

## 1. Context

The Switch compared one value with up to six cases. Each case had one text and an operator of its own (`case_operator_N`); the comparison rules were the text rules of ADR-034 (numbers when both sides are numbers, text otherwise). The If node was rebuilt on a tree of typed conditions (ADR-034, update of the If node; the setting type `conditions`, its editor in the node window, its evaluation in `engine/conditions.py`), so the two nodes that choose the way on no longer felt alike: the If could compare dates, lists and objects, nest groups and name its way out; the Switch could not.

The Switch should be close to n8n's *Switch* in the mode *Rules*, without being a clone: a list of routing rules, each a group of conditions with an optional name for its output, and a fallback output.

Checked in the code before this decision:

- The ports of the Switch are a repeated pattern in the manifest (`case_{n}`, `repeat: 6`; the manifest accepts up to 50), shown or hidden by an editor function (`switch_case_used`) and labelled by another (`switch_case_label`). The server knows a case is unused in two places only: the rule that refuses a connection from it (`SwitchType.connect_error`) and the clean-up that deletes the connection when a setting empties the case (`GraphRepository.update_node`). So 20 rules need a longer repeat, not a new mechanism.
- A port of the Switch that is not connected is a dead end, and a dead end fails the action (`runner._walk_definition`: "the action did not come to its output"). The fallback choice *None* therefore needs a small change in the runner.
- The old Switch, when a value could not be read, left by `else` with the outcome `fail`: the step was a failure and the walk went on. The If node uses the setting *If the node fails* (stop the run or follow the error output) instead.
- A rule that has no condition is already refused by the reader of the tree (`parse_tree`: "the group has no condition").
- There is no Switch node in the live data, and the repository's tests, the handbook examples and the node reference are the only places that hold the old format (`case_1` to `case_6`, `case_operator_N`, `value`). No migration is needed.

## 2. Decision

### 2.1 The rules

The six cases and their `value` are replaced by one setting `rules`, a list of at most 20 rules. A rule is `{"id", "name", "conditions"}`:

- `conditions` is the tree of the If node, written by the same editor, with the same types, operators, limits and evaluation (`engine/conditions.py`). Each condition carries its own left text, so a rule may look at another value than the rule before it. The comparison text is the one of the If node; the rules of ADR-034 for text, numbers and booleans are replaced by the typed conversion (a text that does not fit its type is an error of the node, not a quiet `false`).
- `name` is optional, at most 80 characters, one line. The output and the canvas show it; without one they show *Case N* (N is the place of the rule in the list).
- `id` is a short stable text (`r1`, `r2`, ...). The server gives a rule without an id the next free number of this node (above every id the node had or has now, so an id of a rule that was removed is not given to a new one). A client that changes a rule keeps its id.
- **The first rule that holds takes the run.** The rules after it are not evaluated, so a reference in them that cannot be read is not an error. Sending the data to every matching output is not part of this decision.

### 2.2 The ports, and what moves when a rule moves

The names of the ports stay `case_1` to `case_20` (they were `case_1` to `case_6`), `else` and now `fail`. Port `case_N` is there while the node has at least N rules; `else` is there while the fallback is *Else output*; `fail` is there while *If the node fails* is *Error output*. Keeping the names keeps every connection, history step, assistant tool and test that names a port valid, and the manifest keeps its one pattern.

A port is the place of a rule, a connection is the rule's. So when the list is saved (the node window, the API, the assistant) the server moves the connections with the ids: a rule that moved up or down keeps its connection at its new port, a rule that was removed loses its connection, a new rule has none. This is done in the same transaction as the write of the setting, in two steps (the pair source and port is unique), and it needs the old list: a node that has no stored rules (the default) keeps the connections where they are. A rule that is only renamed changes no connection.

### 2.3 The fallback

| `fallback` | What happens when no rule holds | Ports |
|---|---|---|
| `none` (default) | nothing leaves; see 2.4 | `else` is not there |
| `else` | the node leaves by `else`, the step passes | `else` is there, labelled *Else* or by `fallback_name` |
| `rule` | the node leaves by the port of the rule `fallback_rule` (its id); the step says it was the fallback (`data.matched` is empty) | `else` is not there |

`fallback_name` renames the Else output (at most 80 characters, shown while the fallback is `else`). Choosing a fallback that takes `else` away deletes a connection at `else`, as the error output does (`visible_when`). A `fallback_rule` that names no rule of the node is an error of the check and of the run; removing the rule it names does not change the fallback by itself, the check says it. The choices are three stored values and a rule id, not an index, so moving rules does not change which rule the fallback follows.

### 2.4 None

*None* is the default, as in n8n. It means no connection leaves the Switch for this run. The step **passes** with the note *No rule held and the fallback is None: the action ends here* and the port `none` (a name no connection can have). The action then **ends as passed at this node**: it has no outputs (the contract of the action is worked out at its Output node, which was not reached), and the pipeline goes on with the next step. This follows n8n, which ignores the items of a Switch that match nothing. It is a decision the owner may change (to fail the action instead): it is one place in the runner (`ends_action`) and one line of the decision (`NONE_NOTE`). An output that was taken but is not connected is a different case and is not changed here: it fails the action as every unconnected output does (the pipeline concept will say more). The runner learns it through the result (`NodeResult.ends_action`), not from the port name; the flow view of a run reads the step (a Switch, port `none`, outcome pass) and shows such an action as passed, not as a dead end. A later step that reads an output of that action fails with the usual unresolved-reference message.

### 2.5 Ignore case

The setting stays `case_sensitive` (default on, the shared setting the If node has): *Ignore case* is the same option read the other way round, and one name for both nodes keeps the nodes alike. The node window shows it with the If node's text and note (it applies to the string conditions only).

### 2.6 If the node fails

The Switch gets the setting *If the node fails* as the If node has it, with the same two values (*Stop the run*, *Error output*; no *Continue*, no *Retry on fail*). A condition that cannot be decided (a text that does not fit its type, a reference that cannot be read) is an error of the node: the outcome is `fail`, the port is `fail`, the error kind is `invalid_input`, and the reason names the rule and the condition (`Rule 2 (named): Condition items[0]: ...`). This replaces "to Else with the outcome fail". It is the one change of behaviour for a Switch that has rules in the old sense; there is none stored.

### 2.7 The result

The result keeps its three fields and their meaning:

| Field | Now |
|---|---|
| `output` | the name of the port the node left by: `case_N`, `else`, `none` or the port of the fallback rule |
| `data.matched` | the port of the rule that held, empty when none did |
| `data.cases` | each rule that was evaluated, in order, with its port, its name and its result (`true`, `false`, or `null` for the rule that could not be decided) and the evaluation of its conditions (the same fields as the data of the If node) |
| `data.fallback` | new: when no rule held, `else`, `none` or `rule`; empty otherwise |

`data.value` (the one value compared) is gone, as there is no one value now. A reference to it is a reference to something that does not exist, and the check says so like any other.

### 2.8 The old format

The settings of the six-case Switch (`value`, `case_1` to `case_6`, `case_operator_1` to `case_operator_6`) become `former_settings` with `former_replaced_by: rules`, as the If node did for its five rows: the node keeps them, the check and the run refuse the node with *Old Switch format is no longer supported: set the rules again*, and writing the rules clears them. They are **not converted**: the old comparison (numbers when both sides are numbers, text otherwise, with one operator list) has no typed equivalent that holds for every input, so a conversion would change what a stored Switch does without telling anyone. A wrong conversion is worse than a node that asks to be set again, and there is none in the live data.

### 2.9 Evaluation apart from the action

The decision is a function of the node's settings and a view of the run: `decide_switch(config, view)` returns which rule held, what was evaluated and what the fallback is, with no `NodeResult`, no port name of the walk and no step. `evaluate_switch` turns it into the result an action step needs. A Switch in a pipeline (not part of this decision) can call the first one. Nothing for the pipeline is built.

### 2.10 What stays

The node's place in the menu, its colour and icon, its guardability, its effect (none), the input `in`, the names `case_N` and `else`, the settings of the dialog (`case_sensitive`), the references (`${node...}`, `${var...}`; no secret in a condition), and the check of an unused port: a port beyond the rules cannot be connected.

## 3. Consequences

- The Switch and the If share the setting editor of the conditions, the types, the operators, the limits and the evaluation. A fix in one is a fix in the other.
- A Switch on one value repeats that value in each rule (`${var.priority}` on the left of each); there is no shared value. This is the cost of a rule that can look at anything and is what n8n does.
- The port names are positions, so a document that reads `source_port` (an export, a client) sees `case_2` for a rule that moved. The ids in `rules` say which rule is which.
- `data.value` and the Case N / `case_operator_N` settings are gone; the node reference, the handbook, the assistant's description and the tests that used them are written again.
- The comparison module of the old Switch (`compare`, the operators list of the manifest) is removed; nothing else used it.
- The action that ends at a Switch with *None* has no data: this is a new way for an action to end, and the flow view, the dry run and the history show it as passed with the note.
- Not built: several matching outputs at once (*Send data to all matching outputs*), a shared value for all rules, converting an old Switch, the Switch in a pipeline.
