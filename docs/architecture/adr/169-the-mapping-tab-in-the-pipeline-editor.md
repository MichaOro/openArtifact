# ADR-169: The Mapping tab in the pipeline editor

**Status:** Accepted (steps 1 to 4 and 6 are built; step 5, the order marks, is not built and not released)  
**Date:** 2026-12-09  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-152](152-the-mapping-tab-shows-the-references-as-lines.md) (the tab is no longer for an action only: a pipeline has it, and the "Not built" item "the same tabs in the pipeline editor" is built), [ADR-164](164-the-server-judges-each-reference-for-the-mapping-tab.md) (the codes the tab has words for grow by `output_missing` and `placement_no_contract`)  
**Amended by:** [ADR-177](177-inputs-of-a-guard-action-are-mapped-where-the-guard-is-attached.md) (the places of guards are drawn as lines and are places of the picker: the addendum of 2026-12-12), [ADR-181](181-the-lines-of-the-mapping-tab-run-round-the-cards.md) (a line over a stage frame keeps out of the name and the "+" in its header)  
**Implemented in:** steps 1 to 4 (step 5, the order marks, is not built and not released): `openartifact/templates/graph_editor.html` (the tabs, the history buttons and the panel for every graph), `openartifact/static/js/editor/mapping-targets-model.js` (`placesOf`, `inputPlaces`, the reason `inputs`), `mapping-validity-model.js` (`judgeByEditor`, `output_missing` from `facts.contract`), `mapping-server-model.js` (`UNFIT_CODES`), `mapping-details.js` (`verdictWords`), `editor.js` (`#placesOf`, `#declaredBy`, `#mapFrom`, `#contractChanged`), `openartifact/engine/context.py` (`NodeIndex.of_graphs` lists a branch node of a pipeline wherever it stands), `openartifact/i18n/locales/en.json` and `de.json` (`editor.view_tabs.label`, `editor.mapping_validity.*`, `editor.mapping_create.*`), `tests/e2e/test_pipeline_mapping_tab.py`, `tests/e2e/test_pipeline_mapping_create.py`, `tests/e2e/test_pipeline_mapping_branches.py`, `tests/e2e/test_mapping_validity.py`, `tests/js/mapping-targets-model.test.mjs`, `tests/js/mapping-validity-model.test.mjs`, `tests/js/mapping-server-model.test.mjs`, `tests/js/mapping-details.test.mjs`, `tests/js/mapping-model.test.mjs`, `tests/test_preflight.py`, `tests/test_branching.py`; no migration, no new route  
**Affected chapters:** handbook pages `graph-editor-mapping`, `pipelines-editor`, `pipelines-nodes`, `pipelines-order`, `variables-and-references`, `actions-inputs-outputs`; guides [UI catalog](../../guides/ui-catalog.md) and [Concepts](../../guides/concepts.md)

## 1. Title

How the visual mapping of the Mapping tab (ADR-152 to ADR-164) reaches the pipeline editor: which of it is reused as it is, what has to be added, what a reference means in a pipeline, and in which steps it is built.

## 2. Context

An action has two views, *Definition* and *Mapping*. In Mapping the references between the nodes are lines, a value is mapped with an anchor, a drag and a picker, and the server judges each reference. A **pipeline** maps too (an action node, a pipeline node and the Complete take values from earlier nodes), but its editor shows no tabs, so a mapping there is typed in a window. This section records, from the code (symbols and files are named; line numbers are left out because they move), how a pipeline maps today, what the Mapping tab is made of, and what differs at pipeline level. What could not be established is listed in 2.8. Pipelines with branch nodes (ADR-168) do not exist yet: 2.6 states what the design assumes of them.

### 2.1 How a pipeline maps today

**Which nodes of a pipeline take references.** The manifests (`openartifact/graph/nodes/*.yaml`) say it:

| Node | Setting | Type | What it holds |
|---|---|---|---|
| Action (`action.yaml`) | `input_values` | `mapping` | one text for each input the linked definition declares on its Trigger, stored as `{input name: text}` with only the filled rows |
| Pipeline (`pipeline.yaml`) | `input_values` | `mapping` | the same, for the called pipeline |
| Complete (`complete.yaml`) | `outputs` | `fields` with `field_extra: value` | what the pipeline hands back to a node that calls it: a name, a type and a value (text with references) |
| Trigger (`trigger.yaml`) | `inputs` | `fields` with `field_extra: default` | a default that is rendered when the input is bound; no place for a mapping today |
| Stage (`stage.yaml`) | none | | a stage has no settings and takes no reference |

The branch kinds (If, Switch) are `scopes: [action]` today; ADR-168 gives them a place in a pipeline, with the settings they have.

**How the editor shows and edits them.** One editor class serves both kinds of graph (`static/js/editor/editor.js` `GraphEditor`). A pipeline editor reads, for every placed action and pipeline, the contract of the version that *runs* (`#loadContracts`, `loadContract` of `api.js`, answered by `GET /api/{kind}/{graph_id}/contract`, `graph/contract.py`; ADR-083 addendum 2) and hands it to the lists of values (`#contractOf`). The window of an action node draws `input_values` as one row for each declared input (`MappingControl` in `setting-controls.js`; the rows come from `inputsOf`, and a definition without inputs has no such setting drawn, `unmapped` in `settings-layout.js`). A row is a text field with the suggestions of references (`reference-suggest.js`, `reference-completion.js` `candidatesFor`, which offers an action or pipeline node whose contract declares outputs as `data.NAME`) and the explorer (`explorer.js`); a node is shown by its name and stored by its id (`reference-names.js`, ADR-082). The tests `tests/e2e/test_mapping_explorer.py` (the pipeline editor lists the actions that declare outputs and not the others) and `tests/e2e/test_action_contract.py` hold this.

**How the engine resolves them.** `bind_inputs` (`engine/context.py`) renders the text of each declared input with `RunView.render`, so a reference is resolved against `RunContext` by `resolve`. It is called for an action node in `RunEngine._run_action` and for a pipeline node in `_walk_called` (`engine/runner.py`), *before* the inputs of the context are swapped for the bound ones, so `${input.x}` in `input_values` is an input of the pipeline that places the node, not of the node. After the walk `_place_result` stores the result of the node under its id: `data` is what the Output node (a pipeline: the Complete, by `build_outputs` in `_walk_called`) worked out. A definition that declares no inputs and no outputs leaves **no entry at all** (`_run_action` returns before `_place_result`). The nodes a reference may name by id are the result-bearing nodes of the action definitions and the placements, action and pipeline nodes, of the pipelines (`NodeIndex.of_graphs`); a placement cannot be named by its name. `${card.x}` reads `RunContext.card`, `${now}` is read at each evaluation. `${input.x}` at the top of a pipeline reads the inputs of the context, which hold something only for a dry run that was given inputs (`_entry_inputs`) and for a pipeline called by a pipeline node. A run that starts at a later stage or action starts with `RunContext.initial(card)`: nothing of the earlier entries is there (a resumed run is seeded, `resume_block`), so a reference to an earlier result fails with *has not run yet*.

**What the check says.** `preflight.check` (`graph/preflight.py`) reads every setting of every node of the graph, pipelines included (`_Checker.check_node`): `node_missing`, `reference_unknown_node`, `name_ambiguous`, `reference_malformed`, `card_field_missing`, `input_missing` (against the Trigger of the graph), `secret_missing` and the flow entry `node_not_before`. A reference to a placement is judged by `check_placement_output`: `placement_no_contract` when the definition it runs declares no inputs and no outputs, `output_missing` when it declares no such output. `check_mapping` says `input_not_given` (a required input without a value) and `input_unknown`. These entries carry the `reference` of ADR-164 (the setting, the text, the node), and `?scope=references` runs for a pipeline as for an action: the route is registered for both kinds, and the editor asks with `this.model.kind`. `check_node_by_id` decides `node_not_before` by `_ancestors`, which follows every edge backwards, so it asks only whether the node is in front on *some* path.

### 2.2 What the Mapping tab is made of

| Part | Files | What it does | Specific to an action? |
|---|---|---|---|
| The tabs and the two views | `templates/graph_editor.html` (the bar and the panel, both inside `section.kind == 'action'`), `view-tabs.js`, `editor.js` `#showView` | Definition and Mapping; the choice is not stored | **the template only**; the editor builds `ViewTabs` when the tab list exists and `canvas.setMapping(on)` does not look at the kind |
| The lines | `mapping-lines-model.js` (`occurrencesOf`, `mappingOf`), `canvas.js` `#drawMapping`, `geometry.js` `mappingPath` | a line for each node pair that a `${node...}` reference joins, read from *all* texts of the settings, objects included | no; `canvas.js` already leaves a stage out of the cards (`type.behaviour !== "stage"`) |
| The anchors and the drag | `canvas.js` `#syncAnchor`, the gesture `map`, the key M | an anchor on each node in `#mapSources()` (a node with a root in the tree) | no |
| The picker | `mapping-picker.js`, `mapping-picker-model.js`, `mapping-edit.js`, `mapping-edit-model.js` | value on the left, place on the right, create, edit, move, undo | no; it is fed by `candidates`, `placesOf` and `sources` of the editor |
| The values (sources) | `mapping-model.js`, `reference-completion.js` `candidatesFor` | one list for suggestions, explorer and picker | no; it already takes `contracts` |
| The places (targets) | `mapping-targets-model.js` `placesOf` | by the type of the setting, never by kind: `text`/`lines`, rows, `conditions`, `changes`, `fields` with a `value` | **a gap**: it has no branch for the type `mapping`, so an action node has no place |
| The verdicts | `mapping-validity-model.js`, `mapping-server-model.js`, `mapping-details.js` | the editor judges each reference, the server's word wins (ADR-164) | **a gap**: `judgeByEditor` returns `ok` for a node whose behaviour is `action` or `pipeline`, and `UNFIT_CODES` has no word for `output_missing` or `placement_no_contract` |
| The check | `GET .../check?scope=references`, the `reference` of an entry (ADR-164) | the entries of the check that are about a reference | no; both kinds |
| Words | `i18n/locales/{en,de}.json`, `editor.view_tabs.*`, `editor.mapping*.*` | | seven texts say "action" (`view_tabs.label`, `mapping.action_output`, four of `mapping_validity`, one of `mapping_create`); `action_output` is true for a pipeline node too and may stay |

The reuse is large because of one decision of ADR-079 and ADR-160: a place is decided by the type of a setting and not by the name of a kind, and a value by `candidatesFor`, which takes the contracts of the graph. The one thing that a pipeline needs and an action does not have is the **place for the inputs of a placement**.

### 2.3 What is different at pipeline level

**Sources.**

- *An earlier action or pipeline node*, by id, **only when its definition declares outputs**: `${node:ID.data.NAME}`, with the types and descriptions of the contract (`candidatesFor`, `contract.fields`). A definition that declares inputs only has no data; one that declares nothing leaves no result and the tree does not list it (`buildTree` skips a contract node without data), so it has **no anchor** and nothing to map from it. The check says why for a reference typed by hand (`placement_no_contract`).
- *The inputs of the pipeline* (`${input.x}`, from its Trigger), *the card* (`${card.x}`), `${now}`, and the variables (`${var.x}`: the check does not look at them in a pipeline, `_Checker.variables` is `None` there, and the Edit Fields node that sets one is not a node of a pipeline). `${loop.*}` has no place in a pipeline (`loopNames` is empty there).
- *A branch node* (ADR-168): it `produces_result`, so `candidatesFor` offers its `output` (the port it left by) and `data` as it does for an If in an action, once the node is in `NodeIndex.by_id` (ADR-168, 2.3).
- *A node inside an action* by name is possible at run time (the nodes of a definition record themselves in the context) but names no node of the pipeline, so it makes no line and no mark (the check says `node_elsewhere`, a flow entry that the tab does not show).

**Targets.** The text of each declared input of an action or pipeline node (`input_values`), the value of each field of a Complete, and, with ADR-168, the conditions of an If and the value and the cases of a Switch. A stage takes none. The Trigger's defaults are no place (the same decision as for an action's Trigger).

**The shape of the data.** `input_values` is an object `{name: text}`; the server (`NodeSetting._mapping`) drops an empty text, so a row that has no value has no key. `mapping-text-model.js` already reads and writes a key that is not there in an object as an empty text (`textOrEmpty`, `intoPath`), so a place for an input is a place of the kind `path` with the path `[name]`, as the fields of an Output and the conditions are. The rows are the **declared inputs of the version that runs** (not of the draft of the action): a new input of an action draft cannot be mapped until the action is published, exactly as in the window today.

**Versions.** A pipeline has a draft and published versions (ADR-070). The editor and every mapping change write the **draft**; a run uses the published version once there is one, and the draft before. The contract of a placed action is that of *its* running version, so the rows and the verdicts change at the moment the action is published or its draft discarded (the event `graph.contract_changed`, `#contractChanged`). That handler reads the contracts and draws the open window again; it does not close an open picker and does not redraw the canvas, which the Mapping tab needs (2.8). The tab asks the server only for the draft, and a version shown read-only is judged by the editor alone, as for an action (`#askTheCheck`).

**What is valid only in some positions.**

1. *Order.* The text of `input_values` is rendered when the node starts, so a reference reads only what has run before: in front of it on the line of the pipeline, and in the same run. The check's `node_not_before` is a warning and is about "some path"; the engine's own message is *has not run yet*. A start at a later stage or action makes every earlier result absent (2.1).
2. *A branch not taken* (ADR-168): a reference to a node on a branch the run did not take fails with *has not run yet*, as a reference to a later node does. After a merge the check cannot see it (`_ancestors`, ADR-168 2.6). The editor has the right idea in `availability-model.js` (`available`, `conditional`, `later`, `unknown`, derived from the edges and the branches of If and Switch), but the function returns `null` for any graph that has a stage, with the reason given only in its test ("a pipeline has its own way of going from stage to stage").
3. *The Complete* is rendered after the walk of a **called** pipeline (`build_outputs` in `_walk_called`), so a reference there may name any node that ran. Nothing renders the Complete's outputs for a pipeline that runs by itself, as far as I found (2.8).
4. *Inputs.* `${input.x}` in the settings of a node of a pipeline is the pipeline's own input; in the `input_values` of an action node it is *still* the pipeline's, not the action's.

### 2.4 The experience, as it is and as it would be

Today the owner opens a node, sees one text field for each input, types `${` and gets the suggestions or opens the explorer. There is no picture of which action feeds which, no way to see a broken mapping before publishing except the publish check, and no way to move a mapping. In an action the Mapping tab gives all that. In a pipeline the number of nodes is small and the frames of the stages are large, so what matters is the *lines from one stage to another* and the **verdict** on them: a line to an action that leaves no result, to an output the action does not declare, to an action that has not run yet.

### 2.5 What the verdicts are today for a placement

The editor says nothing: `judgeByEditor` returns `ok()` for a node of behaviour `action` or `pipeline`, because the contract "is another graph's". The editor does hold the contract, though (`#contractOf`; `valueIndexOf(candidates).listed(id, "data.x")` already answers whether the contract lists a value). The server says `output_missing` and `placement_no_contract` for these references, and `check(references_only=True)` already computes them (the definitions are read before the `references_only` branch), but `mapping-server-model.js` keeps only `BROKEN_CODES` and `UNFIT_CODES`, and ADR-164 lists the two codes under "Not built: the words for ...". The two codes are *data* entries (`about: "data"`), so adding them is within ADR-164: no change of the API.

### 2.6 What the design assumes of pipelines with branch nodes

ADR-168 is Proposed and its Switch depends on the rework of the Switch (ADR-167, in progress). This ADR assumes only these things of it, all stated there: a branch node of a pipeline has a result readable by id (`output`, `data`); the places of its settings are derived from the types of its settings (so the conditions of an If and the value of a Switch are places without a change, `mapping-targets-model.js`); a node may stand in a stage, so a mapping line may join two nodes of one stage or a node of a stage and one outside; an edge never crosses the frame of a stage except by its `start` and `end`; the check may report a stage or branch node that the line does not reach. If the Switch rework changes the *types* of the settings of the Switch, its places follow the new types or are listed as "mapped in the node window" (`elsewhere`) until a place for the new type is made: that is a decision of that rework, not of this ADR.

### 2.7 Where the request does not fit the code

1. **The picker would offer a place that does not exist yet.** `placesOf` has no branch for the type `mapping`; without it the tab in a pipeline could draw and remove lines, and a drag onto an action node would answer "no place" (`reason: none`).
2. **A line says nothing of the order.** ADR-164 keeps the flow out of the tab on purpose. In an action that costs little (the whole graph is one chain). In a pipeline the order *is* the question, and the only thing the tab could say about it today is `node_not_before`, which is wrong in both directions around branches and merges.
3. **A reference to a placement without outputs cannot be mapped from the tab.** No anchor, no row in the tree; the owner must open the action and declare an output. That is correct and needs a sentence at the place where the owner looks for the source.
4. **A published pipeline keeps running while the draft is edited.** A line drawn in the tab is a line of the draft; the tab does not say that the published version differs. The chip *Draft has changes* already says it.
5. **The tab for "a pipeline" and the tab for "the nodes of a pipeline called by id" are the same view**; there is no stage-level mapping, because a stage has no settings.

### 2.8 What could not be established

- Nothing was run: no browser, no pipeline with the tab switched on. How readable the lines are across the frames of stages in a real pipeline of 5 to 20 nodes is not known (the canvas draws them over the frames and clips them behind cards; `#drawCover`).
- Whether `availabilityAt` is right for the edges of a pipeline if the stage guard is removed. By the ports in the manifests the edges form one path through the stages (`Trigger.out -> Stage.start`, the stage's `start` output to the first action, an action's `pass` to the next action or the stage's `end`, `Stage.end` to the next stage), so reachability should work; a loop back to the first action and a start at a later stage are the cases I could not decide without a probe on real graphs.
- Whether the Complete's `outputs` of a pipeline that is not called are evaluated anywhere (I found `build_outputs` only in `_walk_called` and in the walk of an action definition).
- How much a question `scope=references` costs for a pipeline: it reads the published content of every placed definition (`graph_for_run`) and, for the names that exist in other actions, the nodes of every other action (`elsewhere`); ADR-164 names the second as a cost to watch. Not measured.
- The handbook is written by another agent in parallel: the pages named in the header are to be read again when the steps are built.
- The behaviour of `${var.x}` in a pipeline: a variable set inside an action is in the shared context, so a reference may work at run time; the check says nothing either way.
- The German texts: only the keys that must change are listed (2.2), not their German words.

## 3. Decision Drivers

- A pipeline is edited by the same editor; the less is forked, the fewer places drift apart (ADR-152 to ADR-164 took ten steps to build).
- The tab must not say what it does not know: a false alarm is worse than none (ADR-162). That applies to order marks above all.
- The tab edits the draft and writes nothing else; it needs no migration and no route.
- The cards must be small enough for one agent in one go, and the first ones must not wait for the branching in the pipeline.
- Pipelines with branch nodes must work with the same code, without a name of a kind in it.

## 4. Considered Options

### Option A: the Mapping tab of the action, in the pipeline editor, with the places and the verdicts of a placement (recommended)

The template shows the two tabs for a pipeline too. `placesOf` gets the type `mapping` (one place for each declared input of the version that runs). The tab knows the two data codes of a placement. The contracts, the candidates, the anchors, the picker, the history and the server's verdict stay as they are. Order marks are a separate, later step.

For: nine tenths of the tab is reused as it is (2.2); the first step is a template and a few texts; the same keys, the same history, the same handbook page. Against: the lines of a pipeline with many stages may cross frames and be hard to read, and the tab says nothing of the order until the last step.

### Option B: a picker only, without the tab

Each input row of the window of an action node gets a button *Map...* that opens the picker with the target fixed to that row. No lines, no tab.

For: the smallest step (the places of A are needed anyway); no layout question. Against: it gives no picture and no verdict, which is what the owner asked for, and the picker without the canvas has no anchor to start from and no line to edit or remove. It is a *part* of A (step 2 of 6.2), not an alternative to it.

### Option C: a separate pipeline mapping view

A new view with a table (one row for each input of each placement, in the order of the line, with its source and a verdict) or a graph drawn for the stages only.

For: it can say the order, because it is built on the line and not on the canvas; it reads well for a pipeline with many stages. Against: a second view, a second set of keys and tests, and the picker has no home in it; roughly three to four times the work of A, with the same data layer (`candidatesFor`, `placesOf`). It is the answer if the lines in A are unreadable in practice, and can then be built on the same data layer.

### Comparison

| | A | B | C |
|---|---|---|---|
| A picture of the mapping | yes | no | yes (as a table) |
| Make, edit, move, remove, undo | yes | make only | new |
| Server's verdict | yes | no | yes, new view |
| Order of the nodes | later, optional | no | yes |
| Reuse | about nine tenths | part | the data layer only |
| Effort (2.1 to 6.1) | about 5 to 7 days in 6 steps | 1.5 days | about 15 to 20 days |
| Risk | low to medium | low | medium |

## 5. Decision

**Option A, built in the order of 6.2, branch nodes last.** The ADR was accepted when steps 1 to 4 and 6 were built (section 11); the one point that is still open is 5.3, point 1.

### 5.1 What is decided

1. **The tab is the same.** A pipeline gets the two tabs *Definition* and *Mapping* in the same place and with the same behaviour as an action: not stored, opens on Definition, flow connections and ports inert in Mapping, the history of ADR-159 for the changes made there, read-only for a version that is shown. The label of the tab list says "graph" and not "action".
2. **The places of a placement.** `placesOf` makes one place for each input the node's definition declares (the version that runs), of the kind `path` with the path `[name]` on the stored object, for a setting of the type `mapping`; the label is the input's name, the help its description, the maximum length that of the field in the window (2000 characters; the server allows more, `MAX_EXTRA_CHARS`), and the number of rows is `max_mapping`. A node that has no definition, or a definition that declares no inputs, has the reason `none` (the picker says so in words). This covers an action node, a pipeline node and, by the type that exists, a Complete (`outputPlaces`, unchanged).
3. **The sources are the ones of the lists.** A node that declares outputs has an anchor and a root; a node that declares none has neither. The words said where the owner looks for the source: *This action declares no outputs. Declare them on its Output node.* with a button that opens the action (the way a pipeline node already links to its definition).
4. **The verdicts of a placement.** `output_missing` and `placement_no_contract` join `UNFIT_CODES` with words in English and German and in the details of a line; the line is drawn as one that does not fit. The editor judges `output_missing` itself from the contract it holds (`listed`), without a network, and the server's word wins where both speak (ADR-164). `placement_no_contract` is the server's alone: the editor never draws a line from a node that has no anchor.
5. **The server changes nothing but tests.** The two entries and the route exist; `scope=references` for a pipeline is covered by new tests, and the time of the question is measured.
6. **The cards of the pipeline editor never name a kind.** The anchors and places come from `candidatesFor` and the types of the settings (ADR-079 addendum 1); a branch node of a pipeline is mapped by what its settings are.
7. **A pipeline's reference to a node inside an action by name** stays without a line and without a mark, as in an action.

### 5.2 What is decided as a conservative default, until the owner says otherwise

1. **No order marks in the first steps.** The tab judges data only (ADR-164). Order is the last step of 6.2 and is released only on the owner's word, because it needs a rule the editor does not have today (2.3, point 2).
2. **The Complete's values are places** (they are in `outputPlaces` already) and are offered as at an action's Output, with the type check of ADR-162 (`type_conflict`). The Trigger's defaults are not.
3. **`${input.x}` is offered as in an action**, from the Trigger of the pipeline. A pipeline that is never called and never dry-run with inputs has no value for it; the handbook says so. No hint in the tab.
4. **A start at a later stage** is not marked in the tab. The handbook says that results of earlier stages are absent then.
5. **The type of an input row** (a number, a flag) is not checked against the value, as an action's inputs are not today; only the fields of an Output are (`placeTypeOf`).
6. **The check's cost** is accepted as it is; a cache of the names of the other graphs follows only if the measurement of step 3 asks for it.

### 5.3 Open for the owner

1. **Order marks (step 5 of 6.2).** Should the tab say *has not run before this node* and *runs only on one branch*? It needs `availabilityAt` to work for graphs with stages and, with branch nodes, a rule for a merge; the server's `node_not_before` is "some path" and would be corrected in the same step. The alternative is to leave it to the publish check, as ADR-164 does for actions.
2. **A hint for `${input.x}`** in a pipeline that nothing calls (default: none).
3. **Whether a first, smaller release (steps 1 to 3 of 6.2) may go before the branching in the pipeline.** They do not depend on it; the owner has asked to wait.

## 6. Consequences

**Becomes possible.** The owner sees which action feeds which, in one picture, with the server's verdict on each reference; makes, edits, moves and removes a mapping with the picker and undoes it; and sees at once that an action leaves nothing to read. Nothing changes for an action. No migration, no route, no setting.

**Becomes harder.** The tab has two kinds of graph to be tested on (the browser tests of ADR-152 to ADR-164 are action-only; a pipeline test set is new). Six of the seven texts that say "action" become neutral, which changes the assets golden with them. A stage frame is large and the lines run over it: if they are unreadable the way out is Option C on the same data layer.

**Not decided and not built.** Order marks (open decision 1), a mapping between nodes of two pipelines, a stage-level mapping (a stage has no settings), mapping into the Trigger's defaults, typed checks of an input row, a hint for the inputs of a pipeline that nothing calls, a cache for the check's names.

### 6.1 Effort and risk by part

Estimates are for one person who knows the code, tests and handbook included; they are guesses, not measurements, and the plus-or-minus is about one half.

| Part | Effort | Risk | Why |
|---|---|---|---|
| The tabs in the pipeline editor (template, texts, ARIA) | S (0.5 to 1 day) | low | the editor builds the tabs when the list exists; the lines, anchors and details need nothing; the assets golden changes with the texts |
| Places of a placement (`placesOf`, the editor passes `inputsOf`) | M (1 to 1.5 days) | low to medium | pure model; `textOrEmpty` exists; picker `help`, `maxLength`, a contract that arrives late or changes (`#contractChanged` must redraw the tab and close the picker) |
| Verdicts of a placement and the words for a source without outputs | M (1 to 1.5 days) | low | two codes and two texts, the editor's own `output_missing` from `listed`, the hint at the node, the action link |
| The server's tests for pipelines, the measurement of the question | S (0.5 day) | low | no code change expected |
| Order marks | M (1.5 to 2 days) | medium | `availabilityAt` for stages, a rule for a merge (ADR-168, 2.6), a server entry; false alarms are the risk |
| Branch nodes in a pipeline mapping | S (1 day) | low | browser tests and handbook; code only where `"action"` is assumed in the canvas for a node of a stage |
| Handbook and guides | S (0.5 day) | low | `graph-editor-mapping`, `pipelines-editor`, `pipelines-nodes` |

Order of risk: the one part that can say something wrong is the order marks; it is built last and only on the owner's word.

### 6.2 Split into implementation steps

Each step is small enough for one agent in one go, ends with a green narrow test run, regenerated goldens in a commit of their own, and the handbook pages it touches.

1. **The tab in the pipeline editor, read and remove** (built, section 7). The template shows the tabs for a pipeline, the label and the seven texts are neutral (English and German), the lines, details, Remove, Undo and Redo work for the references that exist in `input_values` and in the values of a Complete. Tests: `tests/js` for the texts if any, a browser test on a pipeline with two actions that declare outputs (`tests/e2e/test_pipeline_mapping_tab.py`). Handbook: `graph-editor-mapping`, `pipelines-editor`.
2. **The places of a placement** (built, section 8). `placesOf` for the type `mapping`; the editor passes the declared inputs; make, edit and move work for an action node and a pipeline node (and the Complete, which exists); `#contractChanged` redraws the tab and closes a picker that is open. Tests: `tests/js/mapping-targets-model.test.mjs`, `mapping-text-model.test.mjs` for a missing key, a browser test of make, edit, move and undo on a pipeline.
3. **The verdicts of a placement** (built, section 9). `output_missing` and `placement_no_contract` in `UNFIT_CODES`, the words, the editor's own `output_missing`, the hint at a node that has no outputs with the link to the action; the tests of the server for `scope=references` on a pipeline and a measurement of its time. Tests: `tests/test_preflight.py`, `tests/js/mapping-server-model.test.mjs`, `mapping-validity-model.test.mjs`, `mapping-details.test.mjs`, `tests/e2e/test_mapping_validity.py` for a pipeline.
4. **Branch nodes in the mapping of a pipeline** (built, section 10). After the Switch rework and steps 1 and 2 of ADR-168: the anchors and places of an If and a Switch in a stage and between stages, a line between two nodes of one stage, a read-only version of a pipeline with branches. Tests: a browser test with a branch in a stage and one outside; the unit tests of the places for the conditions of an If and the value of a Switch at pipeline level.
5. **Order marks (only on the owner's word). Not built and not released.** `availabilityAt` for graphs with stages, the states `conditional` and `later` as a soft mark of a line and in its details, the server's `node_not_before` corrected for branches. Tests: `tests/js/availability-model.test.mjs` for stages and branches, `tests/test_preflight.py`, a browser test.
6. **Handbook, guides and the ADR** (built, section 11). The pages named in the header are brought up to date, the ADR is set to Accepted with the relation lines on ADR-152 and ADR-164 and an update of the *Not built* lists.

**Dependencies.** Step 2 needs step 1 only for its browser test; steps 1 to 3 do not depend on ADR-168 or on the Switch rework. Step 4 needs step 2, step 3, the merged Switch rework and the steps of ADR-168 that put a branch node in a stage and between stages. Step 5 needs steps 3 and 4. Step 6 is last.

## 7. Implementation notes (step 1)

Step 1 of 6.2 is built: the template shows the two tabs, the history buttons and the `tabpanel` attributes for every graph (`templates/graph_editor.html`); the six texts that said "action" say "graph" (`editor.view_tabs.label`, `editor.mapping_validity.warning.type_conflict`, `editor.mapping_validity.broken.node_missing`, `node_missing_named`, `reference_unknown_node` and `editor.mapping_create.result_new_field`, English and German; `editor.mapping.action_output` stays). The lines, details, Remove, Undo and Redo needed no other change. `tests/e2e/test_pipeline_mapping_tab.py` holds the browser tests; the test that said a pipeline editor has no tabs was removed with the change it described.

Checked against the code as it is now (branch nodes of ADR-168 are built), and where the text above was wrong or incomplete:

- **Confirmed.** The tab list and the panel were the only parts bound to an action; `GraphEditor` builds `ViewTabs` when the list exists and `Canvas.setMapping` does not look at the kind; `#drawCover` and the card clips already treat a stage as a frame, so the lines run over the frames of the stages; `GET .../check?scope=references` answers 200 for a pipeline (the test asserts it).
- **A node is shown by its name (2.1).** True for the nodes of an action, not for a placed action or pipeline node: its card, its lines and the references in the editor carry the name of its **definition**, numbered (`Reader #1`, `Reader #2`) when the definition is placed more than once in the graph. The name set on the node itself is not shown.
- **The drop and the Edit on a placement (2.7, point 1).** The reason was `none` as described, but its words, *takes no references in its settings*, are untrue for a node that takes them in its inputs. A reason `window` was added to `placesOf` (a setting of the type `mapping` is listed as a setting that offers no place yet) with words in both languages: *The values of {node} are written in its window for now ({settings}).* Step 2 removes the reason when the inputs are places.
- **Read-only for a version that is shown (2.3 Versions, 5.1 point 1).** The editor has no such mode. A version is shown read-only in the panel of versions, outside the editor; the only read-only canvas is the flow page of an execution, which has no tabs and never turns Mapping on. Nothing is to be built or tested for it.
- **What a line says of its place.** The details name the setting (*in Answer, setting Inputs*), not the input (`who`); the place of step 2 carries the name of the input.
- **A pipeline with branch nodes.** An If or a Timer stands in a stage and on the line between the stages as before. A reference in the conditions of an If makes a line like any other reference (the kinds produce a result and have anchors); what step 4 adds is making and moving references there, not drawing the ones that exist. A Timer with no reference is grey.
- **Removing the only reference of an input.** The request holds the whole object of the inputs with the text emptied; the server drops the key (`NodeSetting._mapping`) and trims the text around a removed reference; Undo writes the text back.
- **Readability (2.8).** In a pipeline of three stages with one action in each (the usual shape), the lines across the frames are dotted, labelled and readable. Two limits showed: two lines that leave the same card at the same side start on one point, so the pointer finds the longer one and the shorter is selected by the keyboard only near its start, and a line to a card that stands behind another in the same row passes behind that card (the lines run behind the cards by design). No other design was started; a longer pipeline (5 to 20 nodes) was not drawn.

## 8. Implementation notes (step 2)

Step 2 of 6.2 is built: `placesOf` (`mapping-targets-model.js`) has a branch for a setting of the type `mapping`, and the editor passes the declared inputs of the version that runs (`GraphEditor.#placesOf`, from `contracts`) in a new option `inputs` next to `agentInputs`. A drag from an action that declares outputs onto an action or pipeline node opens the picker with one place for each declared input; Map writes the one setting `input_values` (the whole object, the other inputs as they were, the server drops an input left empty); Edit and move work between inputs, between nodes and into the values of the Complete; Undo and Redo cover them. `#contractChanged` closes an open picker and, when the Mapping tab is shown, draws it again and asks the server for its verdicts again. The reason `window` of step 1 is removed with its words and its test.

Checked against the code as it is now, and where the text above was wrong or incomplete:

- **The reason for a node without inputs.** 5.1 point 2 and the step say the reason is `none`. Its words, *takes no references in its settings*, are untrue for a node that does take them in its inputs, so a reason of its own was made, `inputs` (*{node} declares no inputs, so there is nothing to map into. ...*, English and German); `none` stays for a node whose settings take nothing. A node with no definition, a definition that declares no input and a contract that could not be read all say it. A node whose settings hold text places besides `input_values` keeps those and has no reason.
- **What a place holds.** A place is of the kind `path` with the path `[name]` on the stored object, as described; `insertIntoPlace`, `removeOccurrence` and `replaceOccurrence` needed no change (the tests for a key that is not there, an input emptied by a removal and a move between two inputs of one object were green at once and stay as regression tests). The stored object is `{}` for a node that stored nothing (the default of the setting). An input whose stored value is no text, or a stored value that is no object, is a place that takes nothing (`not_text`). A declared input without a name, or a name declared twice, makes no place.
- **The maximum length** is 2000 as in the field of the window (`MappingControl`). The number of rows (`max_mapping`, 5.1 point 2) needs no check of its own: a Trigger declares at most as many inputs (`MAX_FIELDS`, the same constant) as the mapping takes keys.
- **Contract changes.** A browser test shows that the picker stayed open after a publication without the new line in `#contractChanged`, and it is closed now. The redraw of the tab is not shown to be needed: a test in which the anchor of an action goes when it is published with no output was green without the new line as well, so the old handler already led to a redraw by a path that was not looked for. The redraw and the new question to the server are kept as the card asks, and no test claims them.
- **Read-only for a version that is shown** (5.1 point 1, 2.3): not built and not tested, the editor has no such mode (see section 7).
- **The Edit of a reference in an input** opened the picker on a note that nothing can be changed (step 1); it now opens on the place of the input, marked as the current place, as it does in an action.
- **A pipeline with branch nodes.** A Timer takes no reference (it is a node of no place: *takes no references in its settings*); an If in a stage does not hinder a mapping between two actions. The places of an If's conditions come by their type and are not tested here (step 4).
- **A pipeline node** (an action's twin) takes the same places from the contract of the pipeline it calls; a browser test maps into its one input.

## 9. Implementation notes (step 3)

Step 3 of 6.2 is built. `output_missing` and `placement_no_contract` are in `UNFIT_CODES` (`mapping-server-model.js`, so they are kept and weighed after the other three), `verdictWords` has their words in English and German, with the place where the outputs are declared (the Output node of an action, the Complete node of a pipeline), and `judgeByEditor` says `output_missing` itself for a reference `data.NAME` to an action or pipeline node whose contract the editor has read and does not list NAME. The message at a node that leaves nothing to map (`GraphEditor.#mapFrom`) says, for an action or pipeline node whose definition is read and declares no outputs, where to declare them and has a button that opens the definition (`editor.mapping_create.no_outputs_*`, `open_*`). The server has no code change; `tests/test_preflight.py` holds the check for `scope=references` on a pipeline.

Checked against the code as it is now, and where the text above was wrong or incomplete:

- **`listed` cannot be the question (5.1 point 4, 2.5).** `valueIndexOf(candidates).listed(...)` is false both for a definition that declares no such output and for a contract that is not read yet (the candidates of a placement exist only for a contract that has outputs), so it would mark every line of a pipeline as wrong until the contracts have loaded. The editor gets a new fact, `contract(node)`: the names of the outputs the definition declares, or null when the editor has not read them (`GraphEditor.#declaredBy`, from the contracts of `#loadContracts`). A node whose contract is not read is not judged. A definition that declares nothing at all is read and says `output_missing` ("declares no outputs"), which is the check's word for a definition that declares inputs only; for a definition with neither inputs nor outputs the check says `placement_no_contract`, and its word replaces the editor's as soon as it has answered (also where the editor's own verdict is `unfit`, which otherwise wins for its better words).
- **`placement_no_contract` is not "the server's alone" in effect (5.1 point 4).** A line is drawn for every reference that names a node by id, with or without an anchor, so a reference typed by hand to an action with no contract has a line, and before the check answers it is drawn unfit with the words of `output_missing`; the words of `placement_no_contract` come with the answer. Nothing says "the editor never draws a line from a node that has no anchor": it does.
- **The check, the order and ADR-171.** An optional input that reads a node that has not run yet takes its default, a required one fails. The tab judges data only, and the order is a finding about the flow (`about: "flow"`, `node_not_before`), which `recordOf` never keeps, so no verdict of the tab says that a reference to a later node fails; nothing had to change. What the tab says of such a reference is only what the data says: `output_missing` is still true for an optional input (the engine reads the entry of the node first and takes the default while the node has not run, but the reference names a value the definition never leaves, and fails with *field missing* once the node has run, for example in the second round of a loop). The words of the explorer for a node that comes later (*its values are not there yet*) are true as they stand. The text of the check's own `node_not_before` (*may not have run yet*, a warning) is true as well.
- **`node_not_before` is wrong inside a stage (2.3 point 1, 2.7 point 2), measured.** `_ancestors` follows the edges of nodes and not of ports, and the line of a stage is `Stage.start -> first action -> ... -> last action -> Stage.end`, so a node of a stage is an ancestor of the stage node and the stage node is an ancestor of every node in it: a reference to a *later* node of the *same* stage is never reported. Across stages it is reported. This is the case of step 5; it was not changed, and no test pins the wrong answer.
- **The cost of the question (2.8).** Measured with `GET .../check?scope=references` through the test client on a pipeline with 20 placed actions, 38 references between them and 30 other action graphs of seven nodes each: median 81 ms (79 to 85 ms in 15 questions, the first one not counted); the same question for one small action in the same database takes 74 ms, so the part that depends on the placed definitions is a few milliseconds and the rest is the read of the other graphs (`elsewhere`). The full check of the same pipeline takes 83 ms. The editor asks at most once for each change of the graph, 300 ms after it. No cache was built.
- **The hint at a node that has no outputs.** The message names the node by what the editor shows (the name of its definition) and offers *Open the action* (*Open the pipeline*), which goes where a double click on the node goes (`#linkUrl`, with the way back). A node whose contract is not read, a node with no definition and every other kind keep the old message. A definition with inputs only has no outputs and says the same.
- **Not built, as decided.** No mark for the order, none for `${input.x}`, none for a start at a later stage. The words for `file_not_handed` and the other codes ADR-164 left out are not made. The relation lines and the *Not built* list of ADR-164 are step 6.

## 10. Implementation notes (step 4)

Step 4 of 6.2 is built, and the editor needed no change for it: an If, a Switch and a Timer of a pipeline (ADR-168), in a stage and on the line between the stages, are mapped by what the editor already does for any node. The one change is in the engine: a branch node that stands outside a stage is now listed in `NodeIndex.by_id` (`engine/context.py`), so that a later node can read its result by its id in a run. `tests/e2e/test_pipeline_mapping_branches.py` holds the browser tests; `tests/js/mapping-targets-model.test.mjs` and `tests/js/mapping-model.test.mjs` hold the places and the roots at pipeline level.

Checked against the code as it is now, and where the text above and the description of the step were wrong or incomplete:

- **The Switch has `rules`, not a value and cases.** The description of the step and 2.6 name the value and the cases of a Switch. Its setting is `rules` (type `rules`, ADR-167): each rule has the same conditions as an If and an optional name. `placesOf` has a branch for it (`rulePlaces`), so each side of each condition of each rule is a place, labelled with the rule and its name (*Rule 1 (Gold), condition 1: left value*). The text settings of the Switch (`fallback_rule`, `fallback_name`) take no reference (`references` is not set) and are no place. Nothing is listed as `elsewhere`, and nothing was added to `placesOf`.
- **The `"action"` assumptions of `canvas.js`, `editor.js` and `connect-plan.js` (5.1 point 6).** None of them stands in the way of the Mapping view. The canvas decides by `type.behaviour` (a stage is no card) and by `stage_id` (where the card is drawn); the anchors come from the candidates, the drop targets (`#mapTargets`) and the places from the settings. The tests drag onto and from nodes of a stage and of the line, and the lines cross the frames as for an action. The `kind === "action"` tests that remain in `editor.js` ask for the contract of a definition (`#contractOf`, `#declaredBy`, `#placesOf`), the guard shield and the node remembered for the next added node; they are right as they stand. `connect-plan.js` is about the connection menu and has no part in the mapping.
- **A branch node in `NodeIndex` was true in a stage only (2.3, ADR-168 2.3 and 5.3).** The index listed a node that stands in a stage and leaves a result (`stage_id` set), not one on the line, so `${node:ID.output}` of an If or a Switch between two stages failed the run with *the node this reference names does not exist any more in the pipeline*. The check and the editor never said so (the check reads the nodes of the graph itself; the editor lists every node it holds), so the reference was not marked and the run failed. A test that runs it was red for that reason; the index lists every node of a pipeline that leaves a result (an If, a Switch, a Timer) now, wherever it stands. The editor's own judgement was right: a reference to the result of a branch node is neither broken nor unfit, in a stage and outside one, and the tests assert it after the check has answered.
- **The Timer leaves what every result has, and says it has no content.** The manifest lists `output` ("Empty: the node only waits.") and `data` ("Empty, except in a dry run"), and the run records the result of the node like that of any other (`_record`, `RunContext.record`), so a reference to `output`, `outcome`, `success` or `duration_ms` of a Timer resolves and the check accepts it. It has an anchor, as it has in an action definition, and its explorer rows say that it is empty. No result was invented and nothing was hidden: the Timer takes no reference (its one setting is a number), so a drop onto it says *takes no references in its settings* and writes nothing. Whether a node that leaves only the fields every result has should have an anchor at all is left as it is.
- **Read-only for a version that is shown** (6.2 step 4): the editor has no such mode (sections 7 to 9); nothing was built or tested for it.
- **The conditions of an If and the rules of a Switch as places at pipeline level.** They do not depend on where the node stands: the test gives the same node as a node of an action, of a stage and of the line and gets the same places. The If of a pipeline keeps the right side of a unary condition as a place that takes nothing (`unary`).
- **Not built, as decided.** No order mark: a reference from a node of one branch to a node of another is not marked, and neither is the result of a branch that was not taken. The check's `node_not_before` is still "some path" and, inside a stage, is not reported for a later node of the same stage (section 9).

## 11. Implementation notes (step 6): the ADR is accepted

Step 6 of 6.2 is built and changes no code. The handbook pages and the guides named in the header describe what steps 1 to 4 built and no more, the status is *Accepted*, and the relation lines are written on both sides: this ADR amends [ADR-152](152-the-mapping-tab-shows-the-references-as-lines.md) and [ADR-164](164-the-server-judges-each-reference-for-the-mapping-tab.md), and both name it under *Amended by* with an update section (the *Not built* list of ADR-152 loses "the same tabs in the pipeline editor"; that of ADR-164 loses the words for `output_missing` and `placement_no_contract`, which are built; `file_not_handed`, a path or a span in `reference` and a `data_field_missing` entry of the check stay not built).

**Step 5 is not built and not released.** No order mark exists: `availabilityAt` is as it was (it returns `null` for a graph that has a stage), the server's `node_not_before` is as it was, and the tab judges data only. The pages do not describe order marks. They say plainly what the check does as the code is now: it reports a reference to a node that is in front of the reading node on **no** path, it does not know which way of a branch was taken, and it does **not** report a later node of the **same stage** (section 9, measured again for this step with a pipeline of two actions in one stage); a node of a later stage is reported. Whether order marks are built is still the owner's decision (5.3, point 1); the defaults of 5.2 stand.

**What the pages say** (each statement checked against the code as it is now):

- A pipeline has the tabs *Definition* and *Mapping*; the choice is not stored; the lines are the references of `input_values` and of the values of the Complete; make, edit, move, remove and undo work for the inputs of an action or pipeline node and the values of the Complete (`graph-editor-mapping`, `pipelines-editor`, `pipelines-nodes`).
- A placed node is shown by the name of its definition (or of the called pipeline), numbered when the definition is placed more than once.
- A source that declares no outputs has no anchor, and the tab says where to declare them: the Output node of an action, the Complete node of a pipeline (`graph-editor-mapping`, `actions-inputs-outputs`).
- The two verdicts and their words, the editor's own `output_missing` and the check's `placement_no_contract` (`graph-editor-mapping`, `actions-inputs-outputs`, UI catalog).
- An If, a Switch (its rules) and a Timer in the Mapping tab; the Timer takes no reference and its value is empty (`pipelines-nodes`, `graph-editor-mapping`).
- `${input.NAME}` has a value in a pipeline only in a dry run that was given inputs and in a pipeline that a Pipeline node calls (`variables-and-references`, `graph-editor-mapping`); a run that starts at a later stage leaves every earlier result absent, and the tab marks neither (`pipelines-order`, `graph-editor-mapping`).
- The tab judges data only and the check before publishing speaks of the order, with the limits above (`pipelines-order`).
- There is no read-only mode for a version that is shown: the tab *Versions* of the pipelines page draws it without the tabs (`graph-editor-mapping`).

**Open points of 5.3.** Point 2 (a hint for `${input.x}`) and the start at a later stage are decided as the defaults of 5.2: none. Point 3 is moot: the branching of ADR-168 is built and steps 1 to 4 were built in the order of 6.2.


## Addendum (2026-12-11): a required input with a default takes it

A required input of an action that has a default is not "missing": unmapped it takes the default, and now it takes it too when its mapping reads a node that has not run yet (a flow started in a later stage, where the node before it never ran). A required input without a default still fails with `has not run yet`. The inputs of an agent are unchanged.

## Addendum (2026-12-12): the places of guards are drawn as lines

What a guard attached to a stage or an action card gives the inputs of its action ([ADR-177](177-inputs-of-a-guard-action-are-mapped-where-the-guard-is-attached.md), work package P7) is read as texts the watched card holds, after its own settings. A reference to a node there is drawn as the same line from that node to the stage frame or the card, judged with the same words, and its row in the details names the guard and the input with a shield. **Edit** opens the window *Guard inputs – NAME* on that input, not the picker; the picker offers each input of such a guard as a place of the card or of the stage frame (a stage is a drop target then); Remove, Undo and Redo write the place through its own route. A guard on the whole pipeline has no card and makes no line. The same holds in the action editor for a guard on a node.
