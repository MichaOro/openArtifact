# ADR-177: The inputs of a guard action are mapped where the guard is attached

**Status:** Accepted (by the coordinator on 2026-12-12, on the owner's mandate; built in the work packages P1 to P7, closed by P8)  
**Date:** 2026-12-12  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-060](060-guards.md) (an attachment keeps the values of its guard's action, the extension point of §4.4; a value that cannot be bound does the fallback, not fail open), [ADR-067](067-pipeline-actions-and-guard-actions.md) (the declared inputs of a guard action are filled where its guard is attached), [ADR-081](081-guard-versions.md) (`runs_action_id` and `published_fallback` on a guard; the publish answer names the places that no longer fit), [ADR-083](083-inputs-and-outputs-of-actions.md) (the places of guards are consumers of an action's contract and are bound with its rules), [ADR-110](110-guard-handover-and-questions-are-not-answered-by-tools.md) (the block of a handover also carries the results a guard's mapping names), [ADR-147](147-the-mapping-explorer-lists-what-a-mapping-can-take.md) (the explorer of a guard action has the root *Guard values*), [ADR-164](164-the-server-judges-each-reference-for-the-mapping-tab.md) (an entry of the check can be about a guard's place, `guard:<attachment id>`), [ADR-169](169-the-mapping-tab-in-the-pipeline-editor.md) (the Mapping tab draws and writes the places of guards: its addendum of 2026-12-12)  
**Amended by:** [ADR-160](160-a-mapping-is-made-in-the-mapping-tab-with-an-anchor-a-drag-and-a-picker.md) (its addendum 1 of 2026-12-15: the Trigger is a source of the Mapping tab, so `${input.NAME}` in the place of a guard is a line from it and the picker offers it; update of 2026-12-19 below)  
**Relates to:** ADR-082 (the check before publishing gets the codes of 5.4), ADR-088 (a value that depends on a skipped write ends the firing as not observable), ADR-142 and arc42 8.11 (a value is a content string of 100,000 characters), ADR-146 (a value the run keeps in a file arrives whole), ADR-152 and ADR-160 (the lines and the picker the places reuse), ADR-154 (the action of a guard still keeps no files), ADR-171 (an optional input of a node that has not run takes its default), ADR-178 (the binding runs within the sizes the run froze)  
**Implemented in:** migration `0108_guard_attachment_inputs.py`; `models/guards.py` (`GuardAttachment.input_values`), `guards/variables.py`, `guards/schemas.py`, `guards/service.py` (`_checked_inputs`, `set_inputs`, `runs_action_of`, `published_fallbacks`, `places_held`, `places_running`), `guards/monitor.py` (the firing's `inputs`, `FiringFailedError`, `inputs_shown`), `api/guards.py`, `api/rules.py`, `engine/runner.py` (`_GuardHooks.run_body`, `_bind`), `engine/snapshot.py` (`guard_data`), `engine/resume.py` (`references_needed`), `graph/preflight.py` (the guard variables, `check_guard_inputs`), `graph/contract.py` (`mapping_findings`, `consumer_findings`); `static/js/guards/` (`attach-dialog.js`, `inputs-dialog.js`, `guard-popover.js`, `widgets.js`, `library-page.js`, `editor-window.js`, `model.js`), `static/js/editor/` (`guards.js`, `setting-controls.js`, `reference-completion.js`, `mapping-model.js`, `mapping-lines-model.js`, `mapping-targets-model.js`, `mapping-edit.js`, `explorer.js`, `inspector.js`, `canvas.js`, `editor.js`), `static/js/tasks/activity-model.js`, `static/js/execution/flow-page.js`, `templates/components/guard_inputs_modal.html`, `templates/regions/editor/windows/guard_inputs.html`, `ui/regions/editor.py`, `ui/forms/guard.yaml`, `i18n/locales/*.json`; tests: `tests/test_guard_variables.py`, `tests/test_guard_attachment_inputs.py`, `tests/test_guard_inputs.py`, `tests/test_preflight.py`, `tests/test_graph_contract.py`, `tests/test_guard_versions.py`, `tests/test_migrations.py`, `tests/js/guards-model.test.mjs` and the mapping models, `tests/e2e/test_guard_inputs.py`, `tests/e2e/test_guard_inputs_mapping.py`, `tests/e2e/test_guards_page.py`, `tests/e2e/test_guard_versions.py`, `tests/e2e/test_mapping_explorer.py`, `tests/test_handbook_examples_guards.py`  
**Affected chapters:** the [guide of guards](../../guides/guards.md), the [API reference](../../guides/api-reference.md), the [UI catalog](../../guides/ui-catalog.md); the handbook pages `guards-inputs` (the subject), `guards-consequences`, `guards-editor`, `guards-basics`, `guards-runs`, `guards-mistakes`, `actions-guard-actions`, `actions-inputs-outputs`, `graph-editor-mapping`, `expressions-variables`, `expressions-editor`; arc42 5.3, 5.4 and 5.6 (guards), 8.11 (content strings) and chapter 9

Line numbers in this record are those of the branch `integration/pipeline-clarity` at `ac9cde8b`, when it was a concept; they move, the symbols do not. What was built is stated in 5.11, which wins where it differs from 5.1 to 5.10 and from the sketches of section 6; the dated notes under each work package in section 7 keep how it came about.

## 1. Title

How a guard that runs its own action gives that action values from the run it watches: where the values are mapped, where the
mapping is kept, what the engine does with it when the guard fires, what the checks say, and how the editors show it. Included:
the values the system already gives a guard action (`${var.guard_*}`) become visible in the Mapping Explorer and stop being
reported as unknown by the check.

## 2. Context

### 2.1 The owner's decisions (card #587, 2026-12-12, not reopened here)

- The inputs are defined at the **guard action**: they are the inputs its Trigger declares (ADR-083). There is no list of inputs on
  the guard. A guard without an action (rounds, time, repeats, then Ask the user, Notify, Continue) has no inputs.
- Where a guard whose consequence is *Run the guard's action* and whose action declares inputs is attached or edited, in a pipeline
  or in an action, the user maps values onto these inputs: as text or with the visual mapping, from references (Code, Agent,
  Artifact nodes, the trigger of the action, variables) or fixed values. The mapping fields appear only then.
- In the guard action the inputs are read like in any action (`${input.NAME}`), beside the values the system gives (`${var.guard_*}`).
- Existing building blocks are reused with as little specialisation as possible; no system of its own for guards. Outputs of a guard
  back into the watched run are not part of this record.
- The owner's example: a guard on an If node fires at the fifth pass in a row; by mapping, its action gets the record of the last
  rounds; its logic decides whether the run goes on or stops, and says so by On Pass or the failure port.

### 2.2 How an action declares and receives inputs today (ADR-083)

- A definition declares its inputs on its **Trigger** (`graph/nodes/trigger.yaml`, setting `inputs`, type `fields`, `field_extra: default`)
  and its outputs on its **Output** (`output.yaml`, setting `outputs`). A field has a name (`field_schema.NAME`, `[a-z][a-z0-9_]{0,31}`), a type
  (`text`, `number`, `boolean`, `choice`, `list`; `graph/field_schema.py:43`), required, a default and a description. A value is read as its
  type by `field_schema.coerce` (`field_schema.py:53`).
- The node that runs a definition maps the inputs in its setting `input_values` (`action.yaml`, type `mapping`): `{input name: text}`, only
  the filled rows. `SettingSpec._mapping` (`graph/node_types.py:319`) keeps at most `MAX_MAPPING` (30, `node_types.py:51`) names, each a text of at
  most `MAX_EXTRA_CHARS` (100,000).
- `bind_inputs` (`engine/context.py:1211`) renders each mapped text in the run's context, falls back to the default, fails a required input
  without a value, reads a value as its type, and refuses inputs that are together larger than the run's limit (`INPUTS_LIMIT_BYTES`, 8 MiB,
  `context.py:137`). A reference to a node that has not run yet gives an optional input its default or nothing, and fails a required one
  without a default (`_bind`, `context.py:1286`, ADR-171).
- `RunEngine._run_action` (`engine/runner.py:3134`) binds the inputs before it walks the definition (`runner.py:3162`), puts them into
  `context.inputs` for the walk and restores the earlier ones afterwards; `_walk_called` (`runner.py:2822`) does the same for a called pipeline.
  A failed binding fails the action with the message and the error kind `invalid_input`.
- The contract a placement shows, the check validates and the run requires is the one of the version that **runs** (`graph/contract.py`,
  `contract_of` at line 51, `GET /api/{kind}/{id}/contract`, ADR-083 addendum 2). Publishing an action whose contract changes warns about the
  placements that use it (`consumer_findings`, `contract.py:94`: `contract_input_removed`, `contract_input_new`, `contract_output_removed`).

### 2.3 Pipeline actions and guard actions (ADR-067, ADR-068)

- An action has a `purpose`, `pipeline` or `guard` (`graphs.purpose`). A guard runs only a guard action (`GuardService._check`,
  `guards/service.py:669`, 422 otherwise); a stage refuses a guard action. Only a guard action may hold the SQLite node, which reads the
  application's data through the `v_guard_*` views (`engine/guard_views.py`).
- The handbook says a guard action "has the same Trigger and Output, the same inputs and outputs" (`docs/handbook/actions-guard-actions.md:17`).
  **The code contradicts this for the inputs:** see 2.5.

### 2.4 Guards: definition, attachment, versions (ADR-060, ADR-081)

- A **definition** (`models/guards.py:29`, `GuardDefinition`) holds the trigger (event or interval), the condition (`guard` schema of
  `rules/catalog.py:283`), the escalation steps, `fire` (`every` or `once`), the consequence (`pause`, `abort`, `continue`, `run_action`,
  `handover`, `notify`), the `fallback` when its action fails (`pause`, `abort`, `continue` only: `guards/schemas.py:36`) and its own action
  (`action_id`).
- A definition has a draft (its columns) and published versions (`GuardVersion`, ADR-081). Only the published version applies; a definition
  that was never published watches nothing. `freeze_guards` (`engine/snapshot.py:154`) joins every switched-on attachment of the run's graphs
  with the published version of its definition and freezes the guard's own action through `graph_for_run` into `snapshot["guard_definitions"]`.
- An **attachment** (`models/guards.py:96`, `GuardAttachment`) is a definition on a scope: `pipeline`, `stage`, `action` (held by a pipeline),
  `definition`, `node` (held by an action definition, `node` only for kinds with `guardable: true`). It has **no configuration of its own**:
  `id`, `guard_id`, `graph_id`, `scope_type`, `scope_id`, `enabled`, `created_at`. Attaching, detaching and switching act at once and are not
  versions (ADR-081 §2; `_log_attachment`, `service.py:591`, writes the change on both sides). ADR-060 §4.4 already named "parameters per
  attachment: columns or a JSON column on `guard_attachments`, merged over the definition in `guard_data`" as the extension point.
- `guard_data` (`snapshot.py:210`) is what the engine carries for one attachment: the attachment's id, the definition's frozen content and
  `definition_id` (its action). A change of an attachment after the start does not reach the run, except switching it off.
- In a pipeline a guard can be attached to the pipeline, a stage or an action card; an If or Switch on the line of a pipeline (ADR-168)
  cannot carry one (`GuardService._scope_id`, `service.py:531`, accepts only stage and action nodes of a pipeline). In an action every node
  whose manifest says `guardable` can (If and Switch included, `graph/nodes/if.yaml:13`).

### 2.5 How a guard fires and runs its action today

- The monitor (`guards/monitor.py`) evaluates the condition at an event or an interval and dispatches the consequence
  (`Monitor._dispatch`, `monitor.py:542`). `run_action` is `_run_action` (`monitor.py:663`): it calls `hooks.run_body`; when the action passed the
  run goes on and the answer is kept with the firing; when it failed the guard's `fallback` is done (pause, abort or continue).
- The engine's hook is `_GuardHooks.run_body` (`engine/runner.py:462`). It makes a **copy** of the run's context (`runner.py:472`), puts the
  facts in as variables (`guard_name`, `guard_firing` from `guard.runs`, `guard_<fact>` with dots and hyphens as `_`, `runner.py:473-485`;
  the facts `var.NAME` are skipped, `runner.py:475`, they are run variables already), adds `guard_execution` and `guard_task`, and walks the
  definition with a view whose node index holds **only the guard action's own nodes** (`NodeIndex.of_graphs([definition])`, `runner.py:489`)
  through `_run_definition` (`runner.py:3288`), **not** through `_run_action`.
- Consequences, each verified in the code:
  - **A guard action's declared inputs are never bound.** No `bind_inputs` runs for it; `context.inputs` of the copy are whatever the run had
    at that moment (the inputs of the action that was running, or none). A required input is not enforced, a default is not used, and
    `${input.x}` either fails with "there is no input 'x' here" (`context.py:926`) or reads an input of the watched action by accident.
  - **A guard action cannot read a node result of the watched run by reference:** its index does not hold the run's nodes, so
    `${node:ID...}` fails with "the node this reference names does not exist any more". What reaches it from the run today is the card, the run's
    variables (in the copy) and what a SQLite node reads through the views with `${var.guard_execution}`.
  - Its outputs are not worked out (`build_outputs` runs only for a recorded walk, `runner.py:3443`); not needed here.
- **The decision of the guard action.** It passes when its walk reaches the Output through the **On Pass** port (`passed =
  edge["target_port"] == Ports.PASS`, `runner.py:3439`); reaching it through **On Fail** (the Output's second port, shown when *On Fail* is
  switched on, `output.yaml`), or a dead end (`runner.py:3414`), is a failure. Its steps count against a limit of their own (`runner.py:3403`).
  An exception, a timeout (600 s by default) and every other error is **fail open**: recorded as `failed`, the run goes on
  (`monitor.py:552-570`, ADR-060 §2.7).
- **The owner's example against this.** A guard on an If node inside an action (scope `node`) with the condition *Rounds of the scope ≥ 5*
  fires at the fifth entry of the node (`runs` counts each time the flow reaches the node, ADR-060 §5). Its action can decide with an If node:
  true to *On Pass* of the Output (the run goes on), false to *On Fail* (the fallback pauses or aborts the run). **The evaluation of today is
  enough for "go on or stop".** What is missing is only the way in: the action cannot be given a value of the watched run (2.5, first two
  points). Not covered and not needed for the example: "stop and ask the user" as the result of the action (the fallback has no `handover`),
  and a reference that holds the results of the **earlier** rounds of a node (a node's entry in the context is replaced at each visit). The
  record of the last rounds is therefore either built by the watched action (a Code node that appends to its own earlier data, or an Edit Fields
  variable, which is bounded by the 32 KiB of all variables, `VARS_LIMIT_BYTES`, `context.py:131`) and mapped, or read by the guard action itself
  through the SQLite node (`v_guard_steps` has the reason of every visit, `v_guard_outside_agent_content` an agent's output per visit,
  `guard_views.py:41-89`). Both work once this record is built; neither needs a new mechanism.

### 2.6 The values a guard action gets today (`${var.guard_*}`)

From `run_body` and the facts (`monitor.py:328-352`, `engine/telemetry.py:96-116`, the board facts `monitor.py:503-506`):

| Variable | Type | When |
|----------|------|------|
| `guard_name` | text | always |
| `guard_firing` | number | always (times this guard fired on this scope, this firing included) |
| `guard_runs`, `guard_errors`, `guard_passes` | number | always |
| `guard_elapsed`, `guard_idle` | number (seconds) | always |
| `guard_last_status` | text (`pass`, `error`, `none`) | always |
| `guard_execution`, `guard_task` | text (ids) | always (`guard_execution` empty without an execution) |
| `guard_cost` | number | only when the scope has a cost (no node reports one yet) |
| `guard_agent_turns`, `_tool_calls`, `_tool_errors`, `_tokens`, `_repeat`, `_same_tool`, `_repeat_total`, `_idle` | number | only once an agent of the execution did something |
| `guard_agent_since_tool_call` | number | only once an agent called a tool |
| `guard_lane_<id>` | number | only when the condition names a lane; then one for each lane (hyphens become `_`) |

The handbook lists them (`docs/handbook/guards-consequences.md:52-66`). The card's statement (the always / sometimes split) holds.

### 2.7 The check before publishing and `variable_unknown`

`preflight._Checker` (`graph/preflight.py:259`) knows the variables of an action from its Edit Fields nodes only
(`_variables_set`, `preflight.py:248`; `self.variables`, `preflight.py:281`) and warns `variable_unknown` for any other `${var.x}`
(`preflight.py:862-869`). `check()` (`preflight.py:1140`) does not read the purpose of the graph. So `${var.guard_runs}` in a guard action is
warned about, **unless** the action holds a Code node: `_variables_set` then returns `None` and no variable is checked at all. The card's
side finding is right, and incomplete in that second case.

### 2.8 The visual mapping and the explorer (ADR-151 to ADR-164, ADR-169)

- There is **one list** of what can be mapped: `candidatesFor` (`static/js/editor/reference-completion.js:132`). The suggestions of a field,
  the Mapping Explorer (`editor/explorer.js`, model `mapping-model.js`) and the picker of the Mapping tab read it. `buildTree`
  (`mapping-model.js:88`) groups it into roots: the general ones in the order of `GENERAL` (`mapping-model.js:15`: Artifact, `now`, Inputs,
  Loop, Variables) and one root for each node that leaves a value.
- The explorer is one window for the editor. While a modal window is open, it lives inside the topmost one and puts a reference into the
  mapping field that has the focus (`explorer.js:455`, `#put`); a mapping field is any input wired by `suggestReferences`
  (`isMappingField`, `explorer.js:44`). `fitsField` (`mapping-model.js:254`) refuses what a field does not take (a prompt takes only `card.`
  and `input.`) and copies it instead. So a new dialog with mapping fields gets the suggestions and the explorer without new code.
- `MappingControl` (`editor/setting-controls.js:1212`) draws a `mapping` setting as one row per declared input (from `source.inputsOf`), shows node
  names and stores ids (`ReferenceNames`), and wires each row with `suggestReferences` (`setting-controls.js:1243`).
- The Mapping tab draws a line for each reference in the **settings of a node** and writes through the editor's one save path of a node
  setting (`mapping-edit.js`, `saveSetting(node, {key, stored_in: "config"}, value)`); `placesOf` (`mapping-targets-model.js:66`) gives the
  `mapping` setting of a placement a place per declared input. An attachment is not a node and has no setting: the tab knows nothing of it.

### 2.9 Dry run, mocks, resume, the 100,000 rule

- **Dry run.** A guard fires in a dry run as in a real one; its action is frozen through `graph_for_run` without `draft` (`snapshot.py:188`), so
  the mocks of the guard action's nodes (which live in drafts, ADR-087) are not used; the watched nodes' mocks are, and so are their results.
- **Resume.** A handover approval (ADR-110) or a yes/no answer starts a new run seeded with the results later nodes refer to.
  `resume.references_needed` (`engine/resume.py:112`) reads the references in the **node settings** of the snapshot's definitions and pipelines
  only (`resume.py:130`), never the frozen guards.
- **100,000 rule** (ADR-142, arc42 8.11). A mapped text is up to 100,000 characters (`MAX_EXTRA_CHARS`); a text input up to `MAX_TEXT_CHARS`
  (100,000); the inputs of one call up to 8 MiB together and kept outside the 64 KiB of the context. Variables are bounded by 32 KiB together,
  so a long value must never travel as a variable.

### 2.10 What the Guards page and the editors show today

- The guard window (`static/js/guards/editor-window.js`, form `ui/forms/guard.yaml`) has the section *Logic* with the widget
  `action-picker` (`guards/widgets.js:97`): choose the action, *New*, *Edit*.
- The Guards page (`guards/library-page.js`) has a panel with the tabs Overview, Usage (`usage`, `library-page.js:148`, the places a guard is
  attached), Versions, Changes, Preview.
- In the pipeline and action editors one class (`editor/guards.js`, `EditorGuards`) serves every scope: the shield popup
  (`guards/guard-popover.js`, the row `#attachedRow`, `guard-popover.js:182`: switch, name, Detach), the attach dialog (`guards/attach-dialog.js`,
  a combobox), and the *Guards* section of a node window.
- A firing is a line of the History and of the flow page (`tasks/activity-model.js`, `execution/flow-page.js:357`); it keeps the facts, a short
  `detail` (300 characters) and the first 2,000 characters of the action's answer (`monitor.py:49-54`). The steps of a guard action are not steps
  of the execution.

## 3. Decision Drivers

- The owner's decisions in 2.1.
- One mechanism for inputs: the same field list, the same `input_values` shape, the same binding (`bind_inputs`), the same messages and the
  same checks as a placement (ADR-083), and the same list of values for text, suggestions, explorer and Mapping tab.
- Defensive: a guard that is meant to stop a runaway run must not let it run on because a value was missing; nothing fails silently.
- What a run uses is frozen at its start (ADR-060, ADR-081); a running execution is not changed by an edit.
- The 100,000 rule and "values, not storage forms": a long value arrives whole, whether the run kept it inline or in a file.
- Small, separately testable steps.

## 4. Considered Options

### 4.1 Where the mapping of one attachment is kept

- **A. A JSON column `input_values` on `guard_attachments` (chosen).** The same shape as an action node's `input_values`. One row is one
  place, so the mapping goes with the attachment (detach, the delete of its node or graph) without new code. `freeze_guards` already reads the row,
  so the run freezes it with the attachment. It is live like the attachment itself (not a version of anything), which is what ADR-081 says of
  attaching. This is the extension point ADR-060 §4.4 named. One `ADD COLUMN`.
- **B. A table `guard_attachment_inputs (attachment_id, name, text)`.** Relational, but nothing queries a single input; it adds a join, a
  cascade and a second shape for one thing the action node keeps as JSON.
- **C. In the holder graph (a node's config or a graph-level setting keyed by the attachment), versioned with the holder.** It would follow the
  holder's draft and publication like a placement's mapping. But the attachment it belongs to is live and unversioned: the guard would be attached
  at once and get its values only at the next publication of the holder; an attachment on the whole pipeline or action has no node to hold it; and
  detaching would have to clean a graph. Rejected.

### 4.2 Where the guard shows the inputs of its action

- **A. In the guard window under the chosen action, read-only, and per place in the Usage tab (chosen).** The *Logic* widget lists the inputs of
  the chosen action (name, type, required, default) with a link to the action; the Usage tab shows what each place maps. The inputs belong to the
  action (decision b), so the guard shows them where the action is chosen, and the values where the places are listed.
- **B. A tab "Inputs" in the panel of the Guards page.** Close to the owner's wording ("ein eigenes Register"), but it repeats the action's Trigger
  in a second place, is not where the action is chosen, and the per-place values would still belong to Usage.
- **C. A switchable area in the right column, as the agent page has (`OptionsPanel`).** The agent's switch turns on something the agent itself
  defines. A guard defines no inputs; a switch would suggest it does and could be off while the action declares required inputs. Rejected.

### 4.3 Where a place's values are edited

- **A. A dialog "Guard inputs – NAME" from the shield popup and the rows in the attach dialog (chosen).** A modal window (sized by its
  content, the guard's name in the title) drawn by the existing `MappingControl`; the explorer moves into it and inserts into its fields as it does
  for a node window; the suggestions are those of the editor. The attach dialog shows the same rows once a guard that needs them is chosen, so
  attaching and mapping are one step. One implementation for the pipeline and the action editor (`EditorGuards`).
- **B. Inline in the shield popup.** The popup is small and not modal; the explorer joins only modal windows; long values do not fit. Rejected.
- **C. Only in the Mapping tab.** The tab has no place for something that is not a node setting; a guard on a whole pipeline or action has no
  card to draw to. Kept as a later step on top of A (work package P7), not instead of it.

### 4.4 A value that cannot be bound when the guard fires

A guard fires at many moments: at the entry of a scope (nothing in it has run), between rounds, during a node (interval). A mapped reference may
have no value yet, or a value that does not fit the type.

- **A. The binding rules of a placement, and a failed binding is a failure of the guard's action, so its fallback applies (chosen).** An
  optional input without a value takes its default or nothing; a required one without a default fails; a value that does not fit fails. The
  firing says why, with the input's name. The author chose the fallback for "the action could not decide"; a guard that should stop a runaway loop
  then stops it (pause or abort) instead of letting it run.
- **B. Fail open (the run goes on, the firing is recorded as failed).** ADR-060's rule for a guard that crashes. But a missing value is not a crash
  of the guard: it is the action not getting what it needs. Fail open would let a broken mapping silence a safety guard. Rejected.
- **C. Skip the firing.** The condition held and nothing happens; the escalation and `once` counters would be wrong or need a special case. Rejected.

### 4.5 Where the list of guard values lives

- **A. One Python list (`guards/variables.py`), the naming function used by `run_body`, the check and the answer of `GET /api/rules/schemas/guard`
  (chosen).** The three can never differ; the labels and types come from the guard schema of `rules/catalog.py`.
- **B. A JavaScript constant beside a Python one, held equal by a test.** Two sources. Rejected.

## 5. Decision

### 5.1 Model and migration 0108

- `guard_attachments.input_values`: `TEXT NOT NULL DEFAULT '{}'`, JSON `{input name: text}`, only filled rows, the shape of an action node's
  `input_values`. `ADD COLUMN` in the upgrade; the downgrade drops the column (a batch table rebuild). Both directions drop every guard view first
  (all the names of `engine/guard_views.VIEWS`, including those of 0102; they are made again at start), as 0081 and 0101 do; the migration test
  runs with the views installed.
- `guard_data` (`snapshot.py:210`) carries `input_values` of the attachment, so a run uses the mapping it started with.

### 5.2 API

- `AttachmentRead` gets `input_values` (`/api` and `/api/v1`; the MCP `list_guards` shows it, read-only: guard management stays out of MCP, ADR-081).
- `GuardDefinitionRead` gets `runs_action_id`: the action the guard runs where it is attached: the action of the **published** version when its
  consequence is `run_action`, `null` otherwise; for a guard never published, the draft's. The editors read that action's inputs with the existing
  `GET /api/actions/{id}/contract` (the version of the action that runs).
- `POST /api/guard-attachments` takes an optional `input_values`. A new route `PUT /api/guard-attachments/{id}/inputs` with `{"input_values": {...}}`
  replaces the whole mapping (the counterpart of `PUT .../enabled`; both prefixes). It is a live change like attaching: logged on both sides
  (`definition_changes`, kind `inputs_mapped`, the input **names** only, never the texts, ADR-126), announced with the existing change event, and
  effective at the next start of a run.
- Validation, 422 with one sentence each:
  - the texts by the `mapping` setting of the action kind (the same `SettingSpec` as `input_values`: names, at most 30, at most 100,000 characters);
  - the guard must run an action that declares inputs (`runs_action_id` and its contract): "The guard 'G' runs no action that takes inputs";
  - every name must be declared by that contract: "The action 'A' declares no input 'x' (its inputs: a, b)";
  - no `${secret:...}` (a guard action reads its own credentials; a mapping is shown and logged);
  - `${input.*}` and `${loop.*}` only on a `node` scope (5.6);
  - `${node:NAME...}` written by name is stored by id against the holder's nodes (`graph/readable_references.resolve_config`), as a node setting is.
  A reference to a node that does not exist is stored and reported by the check (as for a node setting), not refused.

### 5.3 Engine

In `_GuardHooks.run_body` (`runner.py:462`), when the frozen guard action declares inputs:

1. Make the copy of the context as today and refresh the **copy's** card (`_refresh_card(..., strict=False)` on the copy; the live context is
   only changed between nodes, so an interval guard must not touch it). At the event `fail` (told by `Monitor.fail`, `monitor.py:459`, after the
   failed action has restored the earlier inputs and ended its loops) the copy's `inputs` are emptied before binding, so a mapped `${input.*}`
   fails plainly instead of reading the inputs of another action; the run fails at that event whatever the guard says. The monitor hands the
   event to `run_body` (one keyword more on `Hooks.run_body`).
2. Bind with `bind_inputs({"kind": "action", "config": {"input_values": guard["input_values"]}}, action name, declared, view, inputs_max_bytes)`
   where the view is a `RunView` over the **copy** with the **run's** index (`walk.index`) and the files of the run loaded through
   `_view_with_files` (so a value the run keeps in a file arrives whole, ADR-142, ADR-146).
3. On `ContextError` (and on a damaged file): do not run the action; return `(False, message)`, so `_run_action` of the monitor does the
   fallback and the firing's detail reads `its action failed: Logic Health Guard: input 'history' is required and has no value; pause`.
   In an observed run (ADR-088) a value that depends on a skipped write ends the firing as `failed` with "not observable" and the flow goes on.
4. On success replace the copy's `inputs` with the bound values (the guard action reads `${input.NAME}`; nothing of the watched action leaks in),
   set the `guard_*` variables as today, walk the definition as today.

When the guard action declares no inputs, nothing changes (ADR-083: "a definition that declares nothing runs as before"). A stored mapping
for an input the action does not declare is ignored at run time (the check says so). The decision of the action is evaluated as today (2.5).

The firing gets `inputs`: for each bound input its name, type, length in characters and the first 300 characters, marked as cut when longer.
This is what the History and the flow page show; the value itself reached the action whole. 30 inputs at most, so a firing stays small in
`guard_state` (100 firings are kept, `MAX_FIRINGS_KEPT`).

`resume.references_needed` (`resume.py:112`) also reads the texts of `input_values` of `snapshot["guards"]`, so after a handover approval or a
yes/no answer the results a guard's mapping names are carried into the new run like those a later node names.

### 5.4 Versions and the checks

- **The guard action's contract** is the one of its version that runs, frozen in `guard_definitions` at the start. Publishing the action with a
  changed contract: `consumer_findings` (`contract.py:94`) also counts the attachments of the guards whose published version runs the action, with
  the codes it has (`contract_input_removed`, `contract_input_new`), `where` = "Guard G at stage S of pipeline P". Warnings, the owner decides.
- **The guard's version.** Publishing a guard whose action or consequence changes the inputs its places map: the publish answer gets
  `findings` (an additive list on `PublishedGuard`) with the same words per place; the guard window shows them after publishing. Never an error.
- **The holder's check** (`preflight.check` of the pipeline or action that holds attachments) gets `check_guard_inputs`: for each attachment whose
  guard runs an action with inputs:
  - `guard_input_not_given` (warning): a required input without a value and without a default;
  - `guard_input_unknown` (warning): a value for an input the action does not declare;
  - `guard_inputs_unused` (warning): values stored while the guard runs no action that takes inputs;
  - the references in the texts with the existing rules of `check_reference` (`node_missing`, `reference_unknown_node`, `card_field_missing`, ...,
    at their usual levels: a broken reference is an error), read as a setting of the watched node for a `node` scope and as a setting of the
    graph for the others; the entries carry the `reference` of ADR-164 with the setting `guard:<attachment id>` and name the guard.
  Because attachments are live, these findings describe the next run, not the holder's draft only; publishing the holder asks for
  `acknowledge` as for any finding, and a dry run of the draft refuses to start on an error, with the guard named.
- **At run time** a missing required input, a value that does not fit, a reference that cannot be resolved: the fallback with the message (5.3).

### 5.5 The values the system gives (`${var.guard_*}`) and the check

- `guards/variables.py` holds the list of 2.6 (name, type, the label of the guard schema field it comes from, the condition under which it exists)
  and the naming function `variable_of(fact)` that `run_body` uses (`guard.runs` → `guard_firing`, else `guard_` + the fact with `.` and `-` as `_`).
- `preflight`: `check()` reads the graph's purpose; in a **guard action** a `${var.NAME}` that is a guard variable (the fixed names, and any name
  that starts with `guard_agent_` or `guard_lane_`) is not warned about. Other unknown variables are warned about as before.
- `GET /api/rules/schemas/guard` carries `variables` (the list). The action editor of a guard action (`graph.purpose === "guard"`) reads it once.
- The explorer lists them as their own root **Guard values** (icon shield), before *Variables*: `candidatesFor` takes an option `guardValues` and
  gives each the head `var.guard_` (so `buildTree` makes a root of them; `GENERAL` gets the entry). Each value has its type and text; the ones that
  exist only sometimes say when ("only once an agent did something"). `guard_lane_<id>` is listed once for each lane (`/api/lanes`), with the lane's
  title. The suggestions of a field offer the same entries, since the list is one.
- The Trigger window of a guard action gets one note under its inputs: the guard fills these inputs where it is attached, and gives the guard values
  besides; a button opens the explorer at the root *Guard values*.

### 5.6 What a mapping may name, per scope

| Scope (holder) | `${node:...}` | `${card.*}`, `${var.*}`, `${now}` | `${input.*}` | `${loop.*}` |
|----------------|---------------|-----------------------------------|--------------|-------------|
| `pipeline`, `stage`, `action` (pipeline) | the pipeline's nodes that leave a value (placements with outputs, branch nodes), as a placement's mapping | yes | **no** | **no** |
| `definition` (action) | the action's nodes | yes | **no** | **no** |
| `node` (action) | the action's nodes | yes | yes: the action's own inputs | yes, when the node is in the branch of a For Each or Repeat |

Why `${input.*}` and `${loop.*}` only at a node: the engine enters the scope `definition` **before** it binds the action's inputs and leaves it
**after** it restored the earlier ones (`runner.py:2916-2946` around `_run_action`); a pipeline-level guard fires while any action runs, so
`context.inputs` would be the inputs of whatever ran at that moment. A guard on a node fires only while its action runs (events of the node and
the interval watch of the node), so its action's inputs and loop are the ones in the context; the one exception, the event `fail`, is handled
in 5.3 step 1. The API refuses the other cases (5.2) and the fields
of those scopes say `data-reference-scope="guard"`, so `fitsField` copies an `input.` or `loop.` entry instead of inserting it.

The explorer lists, for the holder being edited, what it lists today; it opens at the watched node (availability marks, ADR-151, for a node scope)
or at no node (the graph scopes).

### 5.7 Editors (pipeline and action, one implementation)

- `EditorGuards` reads the contract of each guard's `runs_action_id` that is attached in the graph (the existing `loadContract`, cached like the
  placements' contracts, refreshed on `graph.contract_changed`).
- **Attach dialog** (`guards/attach-dialog.js`): when the chosen guard runs an action that declares inputs, the dialog shows "Inputs of ACTION"
  with one `MappingControl` row per input below the combobox and grows to its content; *Attach* sends `input_values`. A required input may stay
  empty (the place can be set up before the value exists); the dialog says what will happen.
- **Shield popup row** (`guard-popover.js:182`): the trailing buttons become one flexible icon list (`components/icon-list.js`, fixed order
  *Inputs*, *Detach*, only active entries, no gaps, growing to the left): *Inputs* is there only when the guard needs inputs, and it carries a
  warning mark when a required one has no value. It opens the dialog of 4.3 A.
- **Dialog "Guard inputs – NAME"** (new `guards/inputs-dialog.js`, a template like `guard_attach_modal.html`): one line on what runs and where,
  the `MappingControl` rows (the setting `{key: "input_values", type: "mapping", references: "context", reference_scope: "guard" | "all"}`; the
  control gets the scope as an option instead of the fixed `"all"`), the explorer button of the node windows (`drawExplorerButton`), and *Close*.
  Each change is saved at once (`PUT .../inputs`), as a node window saves its settings; a refusal is shown at the field.
- The *Guards* section of a node window lists the guards as today; a name with a missing required value gets the same mark.

### 5.8 The Guards page

- The *Logic* widget (`action-picker`, `widgets.js:97`) shows below the chosen action a read-only list "Inputs of the action" (name, type,
  required, default) of the version of the action that runs, and the sentence that each place where the guard is attached gives these values. When
  the action declares none, nothing is shown. When the guard's draft chose another action than the published version, a note says that the places
  map the published one's inputs until this draft is published.
- The *Usage* tab lists under each place its values (`history ← ${node:(Summarise).output}`, `rounds ← default 5`), names shown, ids stored,
  and marks a required input without a value, an unknown name and an unused mapping (the words of 5.4).

### 5.9 Trace, history, dry run

- The History line and the flow page line of a firing add the inputs (names and lengths; the flow page the 300-character previews on demand).
- A dry run binds as a real run does, from the watched nodes' results or mocks. A dry run of a guard action by itself (ADR-089) takes its inputs
  as given values (`bind_given`), as for any action; its `${var.guard_*}` are not set there (unchanged; see 8.4).

### 5.10 What does not change

The guard's condition, triggers, escalation, `fire`, the other consequences, the fallback values, the fail-open rule for a guard that crashes, the
handover, and the decision of the guard action (On Pass goes on, everything else does the fallback). No output of the guard action reaches the
watched run.

### 5.11 As built (2026-12-12)

The rule as it stands after the work packages P1 to P8. Where it differs from 5.1 to 5.10 or from the sketches of section 6, this wins.

- **Store and API (5.1, 5.2).** The migration is **0108**. An empty mapping (`{}`, or only empty texts) is always taken, also for a guard that runs no
  action, so a place can always be cleared. A node written by the name its card shows is stored by its id (`readable_references.resolve` with the
  holder's labels); a malformed reference or one to a node that does not exist is stored and reported by the check. The change log entry
  `inputs_mapped` (on the holder `guard_inputs_mapped`) names the inputs whose value changed; a PUT that changes nothing writes no entry; an
  attachment made with values names them in its `attached` entry. `GuardDefinitionRead` has `runs_action_id` and `published_fallback` (the fallback
  of the published version, which a run freezes; `null` for a guard never published). MCP `list_guards` shows `input_values` and `runs_action_id`,
  read-only.
- **Engine (5.3).** `Hooks.run_body` takes `event` and `given` (the list the engine fills with what the firing shows); each consequence gets the
  `Firing`, so a firing keeps the inputs once they were bound, however it ends. The copy's card is read again only when the action declares
  inputs; an action without inputs runs exactly as before. A damaged file is said as `ACTION: <the reason of the file store>`. An optional input
  without a value is listed with the length 0. The binding runs within the sizes the run froze (ADR-178). In an observed run a value of a skipped
  write raises `FiringFailedError`: the firing is `failed` with `not observable: ...; the flow went on`, and the run goes on. A crash or a timeout
  of the guard's action stays fail open.
- **Editors (5.7).** The dialog *Guard inputs – NAME* is a window of the editor's region (`openartifact.editor.windows`, key `guard-inputs`), a
  manifest window whose one field is the action kind's `input_values` setting under its own key, so its ids never clash with an action node's
  window below it. **Inputs** is an entry of the flexible icon list of the guard's row (`ROW_TOOLS`: *Inputs*, *Detach*; the icon `list`, the warning
  glyph `alert-triangle` over it), not a text button. The **attach dialog has the explorer button too** while its rows are shown, and it sends the
  attachment before it closes, so a refusal is said in the dialog. Besides `fitsField`, the suggestions of a field of the scope `guard` leave out
  `input.` and `loop.`, and the explorer says why it copied such an entry. Closing the dialog saves a value that was typed and not yet saved. The
  sentence on an empty required input names `published_fallback`, or "not published, it watches nothing yet". The editors read the contracts of
  their guards' actions when they load and again on `graph.contract_changed`.
- **Checks and versions (5.4).** The holder's check looks at the places a run would freeze: switched on, of a published guard, with the action of
  its published version (`places_held`). The values are walked by the one walk of a node setting, the message prefixed `guard 'G', input 'x': `;
  a name no node has is `reference_unknown_node`; only a node scope judges the order. A finding is told at the watched node, stage or action card,
  and at the graph (`node_id` `null`) for a graph scope. `consumer_findings` counts the places of every guard whose `runs_action_id` is the action,
  switched on or off, with the words of a placement (`mapping_findings`). The publish answer of a guard has `findings` when the action it runs
  changed between the two versions (also for *Publish again*); the guard window and the *Versions* tab of the Guards page show them in one notice.
  A dry run of the draft refuses to start through the check before the start (`check_start`), as for any error.
- **Guards page (5.8).** The *Usage* tab shows **the state** of the values of each place, not the values: "Every required input of its action has a
  value.", the required inputs without a value, the values the action does not take, with the editors' warning mark. The values are seen and changed
  in the dialog and in the Mapping tab. The *Logic* list reads the version of the action that runs; the note on another action is shown also when
  the published version runs none.
- **Guard values (5.5).** `api/rules.py` adds `variables` to the answer of the guard schema (`rules/catalog.py` is unchanged: the reverse import
  would be a cycle). The Trigger note of a guard action names the guard values and says that the inputs are filled where the guard is attached.
- **Mapping tab (ADR-169, addendum of 2026-12-12).** A place on a node, a stage or an action card is read as texts of the watched card: a reference
  to a node is drawn as a line to it, and the picker offers each input of the guard's action as a place of that card (a stage frame is a drop target
  then). *Edit* opens the dialog at the input; *Remove*, *Undo*, *Redo*, a new and a moved reference write the place's whole mapping with
  `PUT .../inputs`. A guard on a whole pipeline or action is mapped in the dialog only. **The picker's sources are nodes**, so a value
  `${input.x}` for a guard on a node is written in the dialog only; the tab refuses an `input.` or `loop.` value for a place of the scope `guard`.
  A required input without a value makes no line.
- **The scope rule (5.6) stays.** `${input.*}` and `${loop.*}` are for a `node` scope only (decision of the coordinator, 8.1): on a graph scope the
  engine would read foreign inputs at `enter`, `leave` and a retry. If it is wanted later, it is a small card of its own (the engine keeps the bound
  inputs of the running action on the walk).
- **Documentation.** The subject lives on the handbook page `guards-inputs` (declare, map, what the action gets, a missing value, the checks, the
  Guards page, and the owner's example of 2.1); `guards-consequences` keeps the binding rules. The help of the field *Logic* says On Pass, On Fail
  and *If its action fails* (8, item 11).

**Not built, by decision:** *Ask the user* as the fallback of a guard action (8.5); a guard on an If or Switch on the line of a pipeline (8.6); sample
guard values in a dry run of a guard action by itself (8.7); a change of fail open for a crash or a timeout of the guard's action (8.10); `${input.*}`
and `${loop.*}` on a `definition` or another graph scope (8.1); setting apart two lines of the Mapping tab that run on top of each other (8.12).
Outside this record as before: an output of the guard's action into the watched run, and a reference to the earlier visits of a node (8.4).

## 6. UI sketches (text)

**Guard window, the *Logic* section** (guard window, right column):

```text
┌ Guard – Logic health ──────────────────────── v3 published ▾ ─ ✕ ┐
│ Used in 2 places. Only the published version applies.             │
│ ┌ Trigger ─────────────────┐  ┌ Then ─────────────────────────────┐ │
│ │ (•) On an event          │  │ Consequence [Run the guard's action▾]│
│ │ Events [Entered]         │  │ If its action fails [Pause the run ▾]│
│ └──────────────────────────┘  │ Firing [Every time ▾]              │ │
│                               └────────────────────────────────────┘ │
│                               ┌ Logic ─────────────────────────────┐ │
│                               │ [Logic Health Guard           ▾]   │ │
│                               │ [+ New] [✎ Edit]                    │ │
│                               │ Inputs of the action (v4 runs)      │ │
│                               │   history   Text     required       │ │
│                               │   rounds    Number   default 5      │ │
│                               │ Each place where this guard is      │ │
│                               │ attached gives these values.        │ │
│                               └────────────────────────────────────┘ │
│                                              [Cancel] [Save draft]   │
└──────────────────────────────────────────────────────────────────────┘
```

**Guards page, tab *Usage*** (the concept's sketch; as built the tab shows the state of each place, not its values: 5.11):

```text
Usage
  Pipeline "Release" › stage "Review"                       On
    history ← ${node:(Summarise).data.log}
    rounds  ← default 5
  Action "Analyze" › node "Check again"                      On
    ⚠ history is required and has no value here
```

**Pipeline editor: the shield popup of a stage, and the dialog** (as built, *Inputs* is an icon of the row's icon list: 5.11):

```text
 Guards of Review
  [● on] Logic health                         [⇄ Inputs ⚠] [✕]
  [● on] Round limit                                        [✕]

┌ Guard inputs – Logic health ─────────────────────── [🌳] ✕ ┐
│ Runs "Logic Health Guard" (v4) when it fires at stage      │
│ "Review". Values are read when it fires.                   │
│ history  required    [${node:(Summarise).data.log}       ] │
│ rounds   · default 5 [rounds                             ] │
│ A required input without a value fails the guard's action: │
│ "If its action fails" decides (now: Pause the run).        │
│                                                  [Close]   │
└────────────────────────────────────────────────────────────┘
```

**Action editor: attaching to a node** (`${input.*}` allowed here; as built the dialog also has the explorer button):

```text
┌ Attach a guard ────────────────────────────────────── ✕ ┐
│ Watch node "Check again"                                 │
│ Guard [Logic health                                   ▾] │
│ Inputs of "Logic Health Guard"                           │
│ history  required    [${node:(Agent).output}           ] │
│ rounds   · default 5 [${input.max_rounds}              ] │
│                                      [Cancel] [Attach]   │
└──────────────────────────────────────────────────────────┘
```

**The guard action's Trigger and the explorer**:

```text
┌ Trigger ───────────────────────────────── ✕ ┐   Mapping explorer
│ Inputs                                       │   ▸ Artifact
│ ⠿ history  [Text   ▾] [✓]          ⋮        │   ▾ Inputs
│ ⠿ rounds   [Number ▾] [ ] 5        ⋮        │       history   text
│ [+ Add input]                                │       rounds    number
│ The guard fills these where it is attached,  │   ▾ Guard values  (shield)
│ and also gives its own values.               │       name         text
│ [Show guard values]                          │       firing       number
└──────────────────────────────────────────────┘       runs         number
                                                       elapsed      number  seconds
                                                       last_status  text
                                                       execution    text
                                                       cost         number  only when the scope has a cost
                                                       agent_turns  number  only once an agent did something
                                                       lane_backlog number  only when the condition names a lane
                                                   ▸ Variables
```

## 7. Work packages

Each package is a branch of its own with targeted tests; the order below can be checked step by step. Migration only in P2 (0108).

**P1 – The guard values are known (the old content of the card).** Goal: 5.5. Files: new `openartifact/guards/variables.py`; `engine/runner.py`
(`run_body` uses `variable_of`); `graph/preflight.py` (purpose, guard variables); `rules/catalog.py` and `api/rules.py` (`variables` in the guard
schema answer); `static/js/editor/reference-completion.js` (`guardValues`), `mapping-model.js` (`GENERAL`), `editor.js` (read the list for a guard
action), the Trigger note; `i18n/locales/en.json`, `de.json`. Migration: no. Tests: `tests/test_preflight.py` (a guard action with
`${var.guard_runs}` and `${var.guard_lane_backlog}` has no `variable_unknown`; a pipeline action still has it; `${var.guard_nonsense}` in a guard
action still has it); a test that every name `run_body` makes from a full set of facts (cost, agent, lanes) is in the list; `tests/js/reference-completion.test.mjs`
and `mapping-model.test.mjs` (the root, its place before *Variables*, the marks); `tests/e2e/test_mapping_explorer.py` (a guard action lists *Guard values*,
a pipeline action does not); the routes golden. Docs: handbook `guards-consequences`, `graph-editor-mapping`, `expressions-variables`. Risk: low.
Parallel with P2.

*Built 2026-12-12 (branch `feat/guard-values-known`), what differs:* `rules/catalog.py` is unchanged: `api/rules.py` adds `variables` to the answer
(empty for the other purposes), since `guards/variables.py` reads its labels from the catalog and the reverse import would be a cycle. The Trigger's
note speaks of the guard values only, because the inputs are not filled where a guard is attached before P2 to P4; P4 extends it. The picker of the
Mapping tab gets the same list (it reads the explorer's). The suggestions' group order is pinned by the handbook page `expressions-editor`, which
names the new group too.

**P2 – The mapping is stored and served.** Goal: 5.1, 5.2. Files: `alembic/versions/0108_guard_attachment_inputs.py`, `models/guards.py`,
`guards/schemas.py`, `guards/service.py` (attach, `set_inputs`, validation, change log), `api/guards.py`, `engine/snapshot.py` (`guard_data`).
Migration: **yes, 0108**. Tests: `tests/test_migrations.py` (up and down with the guard views installed); `tests/test_guards.py` (POST with
values, PUT replaces, names stored by id, each 422 with `match=` on its sentence, a guard without action, a secret, `${input.x}` on a stage,
the change log has names only); `tests/test_routes_golden` regenerated; `tests/ci_tiers.json`. Docs: API reference, guide of guards. Risk:
migration (views). Parallel with P1.

*Built 2026-12-12 (branch `feat/guard-inputs-store`), what differs:* the migration is **0108**, not 0109 as this record first said: the head
was 0107 (`page_tags`) when it was built, and the coordinator assigned 0108. The tests are in a file of their own,
`tests/test_guard_attachment_inputs.py` (`tests/test_guards.py` holds the slow runs; P3 makes `tests/test_guard_inputs.py`), the migration test
in `tests/test_migrations.py`; the OpenAPI contract pin `tests/test_openapi.py` names the new route. The change log entry
`inputs_mapped` (`guard_inputs_mapped` on the holder) names the inputs whose value **changed** (added, changed or taken away), like
`settings_changed` names fields; a PUT that changes nothing writes no entry; an attachment made with values names them in its `attached`
entry. An empty mapping (`{}`, or only empty texts) is always taken, also for a guard that runs no action, so a place can always be cleared.
A malformed reference in a text is stored like one in a node setting (the check of P5 reports it). The MCP tool `list_guards` shows
`input_values` and `runs_action_id` through the read models; its description is unchanged (the MCP golden stays). Nothing in a run changes:
`guard_data` carries `input_values`, the engine does not read them before P3.

**P3 – The engine binds the values.** Goal: 5.3. Files: `engine/runner.py` (`run_body`), `guards/monitor.py` (the firing's `inputs`, the event
handed to `run_body`),
`engine/resume.py` (`references_needed`). Migration: no. Tests: new `tests/test_guard_inputs.py`: **the owner's example** (an action with a loop
over an If node, a guard on the If at *Rounds ≥ 5*, its action maps `${node:...}` of the watched action, its If routes to *On Pass* or *On Fail*:
the run goes on in one case and is paused in the other, at the fifth round); a required input without a value pauses with the message; an optional
input of a node that has not run takes its default; a value of the wrong type fails with the input's name; a 100,000-character text arrives whole
(its length asserted in the guard action); an action without declared inputs sees nothing new; at the event `fail` a mapped `${input.x}` fails
with its message and reads no other action's input; a dry run; a handover approval carries the
mapped node's result (`tests/test_guard_handover.py`). Docs: handbook `guards-consequences` (what the action receives), `actions-guard-actions`
(the inputs are now filled). Risk: the binding runs while the run goes on (interval guard): only the copy is touched. Depends on P2.

*Built 2026-12-12 (branch `feat/guard-inputs-engine`), what differs:* `Hooks.run_body` gets two keywords, not one: `event` and `given`, a
list the engine fills with what the firing shows (`inputs_shown`, `guards/monitor.py`). The consequences of `CONSEQUENCES` get a fifth
argument, the `Firing` (its event and that list), so `_run_action` of the monitor can hand both on and every way a firing is recorded keeps
the inputs once they were bound (also a crash or a timeout of the action after the binding). `_GuardHooks._bind` (`engine/runner.py`) is
step 1 to 3 of 5.3: the copy's card is read as it is now only when the action declares inputs (an action without inputs runs exactly as
before, with no read of the card); a damaged file is said as `ACTION: <the file store's reason>`, without an input's name, because the files
of all inputs are loaded together. In an observed run a value of a skipped write raises the new `FiringFailedError`, which `_dispatch`
records as `failed` with `not observable: ...; the flow went on`, without a stack trace and without the type name a crash gets. An optional
input without a value is listed in the firing with the length 0. The History line and the flow page line name the inputs with their lengths
(`tasks/activity-model.js`, `inputsOf`); the flow page opens the previews on demand under the line (`execution/flow-page.js`). The
handover test is in `tests/test_guard_inputs.py` (pure, on `resume.build` and `build_after`), not in `tests/test_guard_handover.py`. The
Trigger note of a guard action (`editor.inspector.guard_values_note`, P1) now names the inputs too and says that their values are set through
the API until P4 builds the editors. The fail-open rule for a crash of the guard's action (ADR-060 §2.7) is unchanged.

**P4 – Mapping in the editors (first end-to-end package).** Goal: 5.7. Files: `static/js/guards/attach-dialog.js`, new `guards/inputs-dialog.js`
and its template, `guards/guard-popover.js` (icon list), `editor/guards.js`, `editor/setting-controls.js` (`MappingControl` takes the scope),
`editor/mapping-model.js` (`fitsField` for `guard`), `guards/model.js`, i18n. Migration: no. Tests: `tests/js/guards-model.test.mjs`,
`mapping-model.test.mjs`; new `tests/e2e/test_guard_inputs.py`: attach with values in a pipeline (stage) and in an action (node), edit from the
shield, the explorer inserts into the dialog's field, an `input.` entry is copied at a stage, no fields for a guard without action or without inputs,
the warning mark. Docs: handbook `guards-editor`, `graph-editor-mapping`, UI catalog. **With P1 to P3 this delivers the owner's target picture
end to end** (map as text or with the explorer, read in the trigger beside the guard values, decide go on or stop). Depends on P2 (P3 for the effect).

*Built 2026-12-12 (branch `feat/guard-inputs-editors`), what differs:* `EditorGuards` reads the contracts of the actions its graph's guards
run when it loads (and the one of a guard chosen in the attach dialog), with the names from `GET /api/actions?purpose=guard`; the editor's
existing follower of `graph.contract_changed` hands the event on (`EditorGuards.contractChanged`), in the action editor too. The dialog is
a window of the editor's region (`openartifact.editor.windows`, key `guard-inputs`, order 900, template `regions/editor/windows/guard_inputs.html`;
`docs/reference/slots.md` regenerated). For the window rule (ADR-065) it is a manifest window (`nodes`): its one field is the `input_values`
setting of the action kind's manifest, with the label of the place, `reference_scope` and its own key (`guard_inputs`, `guard_attach_inputs`), so
the ids of its rows never clash with those of an action node's window that may be open below it. Besides `fitsField`, the suggestions of a
`guard` field leave out `input.` and `loop.` (`candidatesFor`), and the explorer's copy says why (`editor.mapping.copied_guard`). The attach
dialog also has the explorer button while its rows are shown, and it now sends the attachment **before** it closes: a refusal is said in the
dialog, which stays open with what was typed (before, it closed first and an alert said a refusal). The *Inputs* entry is an icon button (the
icon `list`, the warning glyph `alert-triangle` over it), and both entries of the row are quiet icon buttons (the one hover of the icon lists;
Detach keeps its danger tint). Closing the inputs dialog saves a value that was typed and not yet saved, and opens the popup again with its
marks as they are now. The sentence on an empty required input names the guard's `fallback` as `GuardDefinitionRead` gives it, which is the
draft's: when a draft changed the fallback and is not published, the sentence names the draft's (a read model of the published fallback would
be P6's). The version in the line on top is the published number of the action; an action never published shows none. The Trigger note of a
guard action (`editor.inspector.guard_values_note`) now says that the inputs are filled where the guard is attached, no longer through the API.
Tests: `tests/js/guards-model.test.mjs`, `mapping-model.test.mjs`, `reference-completion.test.mjs`; new `tests/e2e/test_guard_inputs.py` (with the
owner's flow: a node's output mapped with the explorer in the attach dialog, the run, the value on the flow page); `tests/test_editor_slots.py`
and `tests/test_window_rule.py` name the new window.

**P5 – Checks and versions.** Goal: 5.4. Files: `graph/preflight.py` (`check_guard_inputs`), `graph/contract.py` (`consumer_findings` with
attachments), `guards/service.py` and `guards/schemas.py` (`findings` on `PublishedGuard`), the guard window shows them. Migration: no. Tests:
`tests/test_preflight.py`, `tests/test_graph_contract.py`, `tests/test_guard_versions.py` (each code with `match=` on its message; a draft dry run
refuses a broken guard reference and names the guard). Docs: handbook `guards-editor`, `actions-inputs-outputs`. Parallel with P4 after P2.

*Built 2026-12-12 (branch `feat/guard-inputs-checks`), what differs:* the holder's check looks at the places a run would freeze
(`freeze_guards`): switched on, of a **published** guard, with the action of its published version (`guards/service.places_held`). A place that is
switched off, or whose guard was never published, watches nothing at the next start, and an error there must not stop a dry run. The
`graph` package reads the places through call-time imports of `guards.service` (`places_held`, `places_running`), as it reads the guard
values (P1). The texts of a place are checked by the one walk of a node setting (`_Checker.check_text`, taken out of `check_node`), with the
message prefixed `guard 'G', input 'x': ` so that it never merges with a finding of the watched node's own settings. A finding is told at the
node, stage or action card the guard watches (`node_id`), on a whole pipeline or action at the graph (`node_id` `null`, its name); only a `node`
scope judges the order (`node_not_before`). A name no node has is `reference_unknown_node`, the code of a node setting, not `node_missing`. The
texts of names the action does not declare are not walked: they are ignored when the guard fires. `?scope=references` answers the guard
entries already (P7 needs no server change for them). `consumer_findings` counts the places of every guard whose `runs_action_id` is the
action (a never published guard's draft too, since its places map that action), switched on or off, through `graph/contract.mapping_findings`,
the words shared with a placement. The publish answer of a guard has `findings` (`GuardPlaceFinding`: `level`, `code`, `where`, `message`)
when the action it runs changed between the version before and the one made (another action, or none); *Publish again* answers them too. The
guard window shows them after publishing in the confirmation window as a notice (nothing to confirm), the way a blocking finding is shown;
the Versions tab of the Guards page does not show them. A dry run "refuses to start" through the check before the start (`check_start`, which
the dry-run tab asks and which reads the check of every graph of the draft), as for every other error of a draft.

**P6 – The Guards page.** Goal: 5.8. Files: `guards/widgets.js` (`action-picker`), `guards/library-page.js` (`usage`), `guards/model.js`, i18n.
Migration: no. Tests: `tests/js/guards-model.test.mjs`; `tests/e2e/test_guards_page.py`, `test_guard_forms.py`. Docs: handbook `guards-editor`. Parallel
with P4 and P5 after P2.

*Built 2026-12-12 (branch `feat/guard-inputs-page`), what differs:* the *Logic* widget lists the inputs of the version of the chosen action that
runs (`GET /api/actions/{id}/contract`, read once per opening of the window; the heading names that version, an action never published none) as
name, type in the words of the Trigger's type list, and *(required)* and the default in the words of the mapping rows (`model.inputLines`); the
note on another action of the published version (`model.inputsWaitForPublish`) is shown also when the published version runs no action. The
*Usage* tab does **not** list the values of a place (`history ← ...`): it says per place the state of its values in the words and with the mark
of the editors (`model.placeInputs`, built on `missingInputs` of P4): "Every required input of its action has a value.", the required inputs
without a value, and the values the action does not take (a name it does not declare, or values while the guard runs no action that takes
inputs, the two warnings P5 calls `guard_input_unknown` and `guard_inputs_unused`); the link to the place is as before. Listing the values with
the names of their nodes would mean reading the holder graph of every place; the values are seen and changed in the dialog *Guard inputs* of the
place. Three points P4 and P5 handed on: `GuardDefinitionRead` gets `published_fallback` (the fallback of the published version, which a run
freezes; `null` for a guard never published; `guards/service.published_fallbacks`), and the sentence on an empty required input of the attach
dialog and of the dialog *Guard inputs* names it (`model.emptyRequiredText`), or "not published, it watches nothing yet" (the words of the
shield's row) for a guard never published; the publish `findings` are shown after Publish and Publish again of the *Versions* tab of the Guards
page as in the guard window, one implementation for both (`model.keepingFindings` keeps the answer of the version calls; the page opens the
notice once the question has closed); `tests/e2e/test_icon_list_glyphs.py` measures the glyphs of the variant `ROW_TOOLS` (Inputs, Detach) like
those of the other icon lists. The help of the field *Logic* in `ui/forms/guard.yaml` still says "its On Error does the fallback" (8, item 11):
not changed here.

**P7 – The Mapping tab draws and writes guard values.** Goal: lines from a source to the shield of the watched stage, action card or node; the picker
offers "Guard G: input x" as places of that node. Files: `editor/mapping-targets-model.js` (a place kind for an attachment), `mapping-lines-model.js`
(occurrences from the attachments), `editor.js` (`#saveSetting` with `stored_in: "guard_attachment"` → `PUT .../inputs`), `canvas.js`; the server's
`?scope=references` returns the P5 entries. Migration: no. Tests: JS models, `tests/e2e/test_mapping_tab.py`, `test_pipeline_mapping_create.py`.
Docs: an addendum to ADR-169. Risk: the most invasive package (the tab's save path knows only node settings); graph scopes have no card and stay
dialog-only. After P4 and P5.

*Built 2026-12-12 (branch `feat/guard-inputs-mapping`), what differs:* the tab **draws** the values of a place and changes them where they are
changed everywhere else. *Slice 2 (the same day) closes the gap of slice 1:* the picker offers the inputs as places of the watched card (see the end
of this note); `#saveSetting` still has no `stored_in: "guard_attachment"`, the write goes through the `guard:` dispatch of `MappingEdit`.
A place is read as texts the watched card holds (`heldTextsOf` in `editor/mapping-lines-model.js`, after the card's own settings; key
`guard:<attachment id>` as the check names it, path `[input]`), so a reference to a node is an occurrence of the one line from that node to the
card, with the same drawing, label, verdicts, broken badge and details as a setting; nothing new in `mapping-targets-model.js`. The places come from
`model.mappedPlaces` (`guards/model.js`): the attachments of the graph on a node, a stage or an action card whose guard runs an action with inputs,
switched on or off, with the values of the declared inputs only. A row of a place shows the shield and "in NODE, guard "G", input x"; **Edit** opens
the dialog *Guard inputs – NAME* of the place with the focus on that input (`EditorGuards.openInputsAt`, the dialog's `focus`), and a change saved
there redraws the canvas (`#saveInputs` calls `redraw`). **Remove**, Delete on the line, **Undo** and **Redo** write the place's whole mapping with
`PUT .../inputs` (`MappingEdit` reads and writes a `guard:` key through `guardInputs`, `EditorGuards.inputValuesOf` and `saveInputs`, the
latter without blank texts), so the history of the tab covers them. The snapshot of the server's verdicts takes the places
(`snapshotOf(nodes, guards)`), so a change of a place asks the check again; a verdict is still found by the watched node and the text, and
`?scope=references` needed no change (as P5 said). A stage frame now carries the broken badge too (only a guard's place can make it hold a
reference). Graph scopes stay dialog-only. A required input without a value makes no line (the shield's row marks it). Where a place on a stage and
one on an action card in it read the same node, their two lines run almost on top of each other. Tests: `tests/js/mapping-lines-model.test.mjs`,
`mapping-validity-model.test.mjs`, `mapping-server-model.test.mjs`, `mapping-details.test.mjs`, `guards-model.test.mjs`; new
`tests/e2e/test_guard_inputs_mapping.py` (the files the package names, `test_mapping_tab.py` and `test_pipeline_mapping_create.py`, are unchanged
and pass). Docs: handbook `guards-inputs` (section *In the Mapping tab*), `graph-editor-mapping`, the UI catalog, an addendum to ADR-169.
*Slice 2:* `placesOf` (`editor/mapping-targets-model.js`) takes `guards` (`model.inputPlacesOf`: the attachments on that node, on or off, whose
action declares inputs, with their whole mapping) and gives one place of the kind `path` per input after the settings (key `guard:<id>`, path
`[input]`, group "Guard "G"" with the shield in the picker, label "input x", 100,000 characters, `referenceScope` `all` on a node and `guard`
elsewhere). So a card with no place of its own becomes a target, a stage frame is a drop target when a guard on it takes inputs (`canvas.js`
`#startMap`, `#endMap`), and a value goes in as into an input of an action node (into an empty input as its text, appended to a text that is
there; every type is a text field, as in the dialog). `createReference`, `editReference` (a move into a guard's input) and its roll back write
through the `guard:` dispatch, so Undo and Redo take them like any created reference, and the server's refusal is shown in the picker as for a
setting. `choiceOf` refuses an `input.` or `loop.` value for a place whose `referenceScope` is `guard` (`why_guard_scope`); the picker never
offers such a value (its values are those of a node: the Trigger has no anchor), so the rule of §5.6 cannot be reached from the tab and a
guard's place on a node gets `${input.x}` in the dialog only. Two lines into a stage frame and into an action card in it that read the same node
still run almost on top of each other: the tab has no rule that sets apart two lines between different cards (it merges the references of one pair
into one line and keeps the way back on the other side, `MAPPING_LANE`), so nothing was added.

**P8 – Close-out.** This ADR becomes *Accepted* with what was built; the relation lines on ADR-060, ADR-067, ADR-081 and ADR-083 (both sides); the
README index; arc42 chapter 5 (guards) and 8.11 (the inputs of a guard action follow the standard length); handbook cross-check
(`tests/test_handbook_examples_guards.py`).

*Built 2026-12-12 (branch `docs/guard-inputs-closeout`):* the status is *Accepted*; 5.11 states what was built and section 8 says of each point
where it was closed or why it is deferred. The relation lines are written on both sides for ADR-060, ADR-067, ADR-081, ADR-083, ADR-110, ADR-147,
ADR-164 and ADR-169; the others this record touches are *Relates to* (they apply unchanged). The help of the field *Logic* in `ui/forms/guard.yaml`
(en, de), the description of the guard API and the guide say On Fail and *If its action fails* instead of "its On Error does the fallback" (the
forms golden and the OpenAPI hash of the routes golden change with it). The handbook tells the subject as one story on `guards-inputs` with the
owner's example; `guards-mistakes` lists the refusals of a place's values, pinned in `tests/test_handbook_examples_guards.py`. The e2e test of
P4 and a comment of the monitor are ruff-clean. The README index and arc42 (5.3, 5.4, 5.6, 8.11, chapter 9) name the record.

## 8. Open points and risks, each with a recommendation

Each point ends with its state after P8: **closed** (where) or **deferred** (why).

1. **`${input.*}` and `${loop.*}` only on a node scope.** The owner named "a value of the action's trigger" as a source. On a node it works; on the
   whole action it would read the wrong inputs at `enter` and after `leave`. *Recommendation:* ship the restriction with a clear refusal; if needed
   later, let the engine keep the bound inputs of the running action on the walk and allow it for `definition` (a small engine change, its own step).
   **Closed by decision** (coordinator, 2026-12-12): node scope only, refused by the API (P2), left out of the suggestions and copied by the explorer
   (P4), refused by the Mapping tab (P7). Definition-scope inputs are not built; a small card of their own if wanted.
2. **Live mapping, versioned holder.** A mapping can name a node that only the holder's draft has (or that its draft deleted). *Recommendation:* keep
   the mapping live like the attachment (ADR-081) and rely on the holder's check (P5) and the fallback at run time; do not version attachments in
   this card. **Closed:** built so (P2, P3, P5).
3. **A failed binding does the fallback, not fail open.** This is stricter than ADR-060 §2.7 for a crash. *Recommendation:* keep it (4.4 A); the
   firing says why, and a guard author who prefers to go on sets the fallback to *Continue*. **Closed:** built so (P3); the handbook says how to
   choose *Continue* (`guards-inputs`, `guards-consequences`, `guards-runs`).
4. **The record of the last rounds is not one reference.** *Recommendation:* document the two patterns (an accumulating Code node mapped in; the
   SQLite node in the guard action reading `v_guard_steps` with `${var.guard_execution}`) in the handbook with P3; a reference to the earlier visits
   of a node is a separate card if the owner wants it. **Closed** for the documentation (handbook `guards-inputs`, the owner's example);
   **deferred** for a reference to the earlier visits of a node: not asked for, a card of its own if wanted.
5. **"Stop and ask me" as the result of the guard action.** The fallback has no *Ask the user*. *Recommendation:* not in this card (the example
   needs go on or stop); a fallback `handover` would reuse `_handover` of the monitor and is a small separate card. **Deferred by decision:** not
   built.
6. **A guard on an If or Switch on the line of a pipeline** cannot be attached (2.4). *Recommendation:* out of scope; a guard on the stage or the
   action card watches the same loop. **Deferred by decision:** not built.
7. **A dry run of a guard action by itself** has no `${var.guard_*}`. *Recommendation:* a later small step: offer sample guard values in that dry
   run, from the list of P1. **Deferred by decision:** not built.
8. **Size.** Up to 30 inputs of 100,000 characters each, within the 8 MiB of the inputs of a call; the copy lives only while the guard action runs.
   The firing keeps 300 characters per input, marked when cut. *Recommendation:* no lower limit anywhere; the preview is a display, the value is whole.
   **Closed:** built so (P2: a text of 100,000 characters is kept and one more is refused; P3: a text of 100,000 characters reaches the action whole,
   the preview keeps 300).
9. **The draft of a guard runs another action than its published version.** The places map the published one until publication. *Recommendation:*
   the note in the guard window (5.8) and the publish findings (5.4). **Closed:** built so (P5, P6).
10. **Fail open on a crash of the guard action stays** (a step limit exceeded, a timeout). *Recommendation:* not part of this card; worth its own review,
    since a guard that should stop a loop then lets it run. **Deferred by decision:** unchanged; a review of its own if wanted.
11. **Texts that disagree with the code** (fix with the packages): the handbook's "same inputs and outputs" for a guard action (2.3, 2.5); the
    help of the *Logic* field says "its On Error does the fallback", while the Output's second port is *On Fail*. **Closed:** the handbook page
    `actions-guard-actions` says how the inputs are filled (P3); the help of *Logic* (en, de), the API description and the guide say On Fail and
    *If its action fails* (P8).
12. **Two lines on top of each other** (found in P7). A place on a stage and one on an action card in it that read the same node draw two lines that
    run almost on top of each other; the tab has no rule that sets apart two lines between different cards. **Deferred by decision:** not built; a
    rule of the Mapping tab for every kind of line, not one for guards.

## 9. Consequences

- A guard action becomes an ordinary action with inputs: what an action declares is filled where the guard is attached, with the rules, messages and
  limits of a placement. Guards without an action do not change.
- One new column, one new route, two new fields on the read model of a guard and one on that of an attachment; no new kind, no new reference kind,
  no list of inputs on the guard.
- The guard values become visible and checked, from one list.
- Harder: a mapping that lives on an attachment is not part of any version; the checks have to say what it will do at the next start.
- Not built, by decision: the items 1 (graph scopes), 5, 6, 7, 10 and 12 of section 8; outputs of a guard into the watched run.

## Update (2026-12-12): setting apart the lines that ran on top of each other (8.12) is built by ADR-181

The item 8.12 is no longer "not built": [ADR-181](181-the-lines-of-the-mapping-tab-run-round-the-cards.md) gives every line of the Mapping tab a place of its own on a side of its card, lets a line go round the cards in a lane of its own, and puts the shield of a guard's place in the label of its line. What this record says about the places of guards in the tab (5.7 to 5.11) is unchanged.

## Update (2026-12-19): the Trigger is a source of the Mapping tab, also for the places of guards (ADR-160 addendum 1)

Since f5331373 (2026-12-15, *feat(mapping): offer the declared inputs of a Trigger as sources*) the Mapping tab reads `${input.NAME}` as a reference to the Trigger of the graph, in the action and in the pipeline editor alike (one code; [ADR-160](160-a-mapping-is-made-in-the-mapping-tab-with-an-anchor-a-drag-and-a-picker.md), addendum 1). The rule of 5.6 is unchanged; what 5.11 (*Mapping tab*) and P7 (slice 2) say of `${input.x}` in the tab is not true any more:

- **A line.** A place is read as texts of the watched card (`heldTextsOf`), so `${input.NAME}` in a place is a line from the Trigger to that card, like the same text in a setting of the card (`occurrencesOf` and `triggerOf` of `editor/mapping-lines-model.js`). A name the Trigger does not declare makes that line `unfit` with `input_missing` (`judgeInput` of `editor/mapping-validity-model.js`); the check says the same of the text of the place (`check_guard_inputs` walks it as a setting, `check_reference` of `graph/preflight.py` reports `input_missing`). Fixed values, `${card.*}`, `${var.*}`, `${loop.*}`, `${now}` and a required input without a value still make no line.
- **The picker.** "The picker's sources are nodes" and "the Trigger has no anchor" no longer hold: a Trigger that declares inputs has an anchor, and the picker offers its inputs as its values. Into a place on a node (`referenceScope` `all`) `${input.x}` goes like any value, so it is no longer written in the dialog only. On a stage or an action card (`referenceScope` `guard`) `choiceOf` refuses it with `why_guard_scope`, so the rule of 5.6 is now reached from the tab, by a drag from the Trigger of a pipeline.

Section 2.2 names the rule of a field name as `field_schema.NAME`, `[a-z][a-z0-9_]{0,31}`. That constant is gone since f9c24a29 (2026-12-15): the names of the fields, the declared inputs of a guard's action among them, follow the profile `data_name` of [ADR-186](186-names-of-declared-values-are-checked-in-one-module.md) (`validation/names.py`: ASCII letters of either case, digits and `_`, a letter or `_` first, at most 32 characters).
