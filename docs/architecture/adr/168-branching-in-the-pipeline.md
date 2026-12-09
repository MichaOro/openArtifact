# ADR-168: Branching in the pipeline: If, Switch and Timer as nodes of a pipeline

**Status:** Accepted  
**Date:** 2026-12-09  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-013](013-execution-engine-and-runs.md) (the rule "Order": the line of a pipeline is a graph and `pipeline_chain` lists the places a run can be at), [ADR-027](027-execution-flow-by-replay-over-the-frozen-snapshot.md) (the rule "only nodes of action definitions leave steps": the If and Switch nodes of a pipeline leave a step too)  
**Amended by:** —  
**Implemented in:** steps 1 to 3. Step 1 (card #598): `openartifact/graph/manifest.py`, `node_types.py`, `repository.py`, `preflight.py`, `nodes/if.yaml`, `nodes/switch.yaml`, `openartifact/engine/runner.py` (`_run_branch_node`, `_run_actions`), `branching.py`, `context.py`, `flow.py`, `neighbours.py`, `openartifact/assistant/tools_graph_edit.py`, `openartifact/static/js/editor/node-types.js`, `connect-plan.js`, `clipboard.js`, `editor.js`, `openartifact/static/js/execution/visit-model.js`; step 2 (card #600): `openartifact/engine/chain.py` (`Line`, `LoopRule`, `is_branch`, `node_after`), `engine/runner.py` (`_walk`, `_leave_behind`, `_start_run`, `_position`), `engine/targets.py` (`starts_at_trigger`), `engine/flow.py` (`_pipeline`), `graph/preflight.py` (`check_line`), `graph/nodes/if.yaml`, `switch.yaml`; step 3: `graph/nodes/timer.yaml`, `engine/chain.py` (`decides`, `open_end`), `engine/runner.py` (`_walk`, `_run_actions`), `engine/flow.py`, `engine/executors.py` (`_timer`), `graph/preflight.py` (`check_branches`)  
**Affected chapters:** arc42 chapters 05.06 (execution engine internals) and 06.06 (start of an execution); handbook pages `pipelines-order`, `pipelines-nodes`, `pipelines-editor`, `node-if`, `node-switch`, `node-timer`, `graph-editor-connections`, `execution-trace-steps`, `pipelines-dry-run`, `lookup/lookup-node-index`

## 1. Title

How a pipeline can branch: the nodes If, Switch and Timer as nodes of a pipeline, inside a stage (between actions) and outside a stage (between stages), reading the values that actions hand back.

## 2. Context

If, Switch and Timer exist today only inside an action definition. A pipeline cannot route by the result of an action: the line of a pipeline is a chain, and the way inside a stage is decided by *On Pass* and *On Error* alone. This section records how the code works now, from the code (symbols and files are named; line numbers are left out because they move), what a branching node would need, and where the idea does not fit the code. What could not be established is listed in 2.8.

### 2.1 How a pipeline runs today

**The line.** `RunEngine._execute` (`engine/runner.py`) builds `pipeline_chain(nodes, edges)` (`engine/chain.py`). The function starts at the Trigger, takes the one edge from `Trigger.out`, and follows one hop at a time: a stage continues by its `end` port, a pipeline node by its `out` port. It stops at the first node that is neither a stage nor a pipeline node (a Complete, or any other kind), at an open end, or at a node it has already seen. The result is a list of entries: a stage `{id, name, first_action_id, actions}` or a pipeline entry `{id, pipeline_id}`. `RunEngine._walk` is `for entry in chain[start:]`. The step limit (`walk.step()`, default 1000) counts actions and the nodes inside their definitions.

**Inside a stage.** `_run_actions` starts at the action the `start` port of the stage points at (else the action farthest to the left), runs it (`_run_action`, which walks the definition from its Trigger to its Output, `_walk_definition`), and takes `pass`, or, for a failed action, the port that `_action_failed` names by the setting *If the action fails* (`fail`, `continue`, `error_output`). The target of the edge decides what follows: an action (`action = target["id"] if target["kind"] == ACTION`), anything else (in practice the `end` of the stage) leaves the stage. A port without an edge ends the run as failed (`"X" has no On Pass connection`). A loop back to the first action enters the stage again.

**Complete.** The engine never visits a Complete: the chain ends before it, and a run is `done` when the last entry is done, with or without a connection to the Complete (handbook `pipelines-order`). A called pipeline hands back the outputs of its Complete (`_walk_called`, `build_outputs`) after its walk, read from the first node of that kind (`_declared`). A Complete is `fixed`, so a pipeline has exactly one.

**Ports and rules.** An output has at most one edge (unique index `ux_graph_edges_output`; `GraphRepository.connect` replaces the old edge), an input takes several. The rules are `NodeType.connect_error` and its subclasses in `graph/node_types.py`: a stage's `end` is fed by its own actions only, an action connects to actions of its own stage or to the end of its own stage (`ActionType`), the `start` of a stage points at an action of that stage (`StageType`), every other kind may not point at an action and may point at a stage only at `start`. `validate_edge` (`graph/rules.py`) looks at ports and these rules; it does not look at the scope of a kind. A read-only check of `validate_edge` against these rules shows that they today allow `Stage.end -> If` and `If -> Stage.start`, and refuse `Action.pass -> If` and `If -> Action`; the chain stops at the If, so a stage behind it is not part of the pipeline.

**What lives in a stage.** Only actions. `GraphRepository.add_node` refuses a `stage_id` on any other kind ("Only actions belong to a stage"), `pipeline_chain` collects the actions of a stage by `kind == ACTION`, `NodeUpdate` has no `stage_id` (a node cannot change its stage), and the editor assumes it in `connect-plan.js` (`kindsFor`: inside a stage only an action), in `editor.js` (`#addAction`, `#persistPosition`) and in the "+" of a stage. The column `graph_nodes.stage_id` itself has no such restriction (a nullable foreign key; `kind` is a 16-character string), so no migration is needed for a node other than an action to sit in a stage.

**Status and history.**

- `run_stages` holds one row per chain entry (`pending`, `running`, `passed`, `failed`, `skipped`), written in `_start_run` and updated for the entries of the run's own pipeline (`_save(stage_state=...)`). `skipped` is set only at the start, for entries before the start entry that were not passed earlier. The list reaches the API as `RunRead.stages`; I found no use of it in the browser code.
- The run row holds `stage_id` and `action_id` (where the run is). `_execute` finds its start index with `next(i for i, e in enumerate(chain) if e["id"] == stage_id)`, so a value that is not a chain entry would break it. The execution row keeps the names of the stage and action it started at and ended at (`engine/history.py`).
- Steps (`run_node_results`) exist only for nodes inside action definitions (plus the failed step of an action whose inputs could not be bound). The path through stages, actions without a definition and called pipelines is **replayed** from the frozen snapshot (`engine/flow.py`, ADR-027): `_Replay._pipeline` iterates the chain, `_actions` follows `pass`/`error` by what the steps say, and `_groups` cuts the steps into one group per run through a definition at every Trigger step. The flow view draws nodes the replay did not reach as `not-run` (dimmed), nodes before the start entry as `skipped`.

**"A stage that the line from the Trigger does not reach is not part of the pipeline."** This is ADR-013 (rule "Order") and the text of `pipeline_chain`. Its effects are in the callers of `pipeline_chain`: the start (`pick_start` in `engine/targets.py`: "That stage is not part of the pipeline", also in `check_start` and `resolve_target`), the stage pickers (`GET /api/pipelines/{id}/stages`, `tasks/service.py`), the places of an action for a dry run (`engine/dry_run.py`, `placements_of_action`), the guards' handover (`_GuardHooks._position`), the status rows (`_start_run`) and the flow replay. The check before publishing (`graph/preflight.py`) has no entry for an unreachable stage: today the stage is silent in the check and refused only when someone starts at it.

### 2.2 What a branching node needs at pipeline level

- **Manifest.** `if.yaml`, `switch.yaml` and `timer.yaml` have `scopes: [action]`. `kinds_in(PIPELINE)` is what `add_node` consults, so a pipeline refuses them today. Ports: If `in` / `pass`, `not_pass`, `fail` (shown only with *If the node fails: Error output*); Switch `in` / `case_1` to `case_6` (shown while used, by the function `switch_case_used`) and `else`; Timer `in` / `out`. These ports and the result fields (`output`: the port left by; `data`) are all that a pipeline may depend on: the Switch is being reworked elsewhere, so no code of this decision may name a case, only follow `NodeResult.port` and ask the node type which ports are in use.
- **Rules that are missing.** (a) An edge must not cross the frame of a stage except through the stage's own `start` and `end`: a node of a stage may point at nodes of the same stage and at that stage's `end`, a node outside a stage must not point into a stage's nodes. Today nothing says this, because only actions had a `stage_id`. (b) `ActionType` must allow a branch node of the same stage as target; the branch kinds must allow an action of the same stage, another branch node of the same stage and the stage's own `end` as target (inside), and a stage's `start`, a pipeline node, a Complete and another free branch node (outside). (c) The first node of a stage stays an action (`StageType` unchanged).
- **The engine step.** A branch node is run by the executor that exists (`EXECUTORS[kind].run(node, limits, view)`: `_if`, `_switch`, `_timer` in `engine/executors.py`, over `evaluate_if`, `evaluate_switch` in `engine/branching.py`) and leaves by `NodeResult.port`; a failed node follows `_node_failed` (`on_failure`). Two details of `_walk_definition` must be repeated at pipeline level: the view the executor reads is not the bare `RunView(context, index, ...)` but that view *with* the frozen limits and `decimal_separator` (a missing separator reads numbers silently with the default one), and a run observed by the observe mode ends as done when a reference needs what a skipped write would have made (`depends_on_skipped`, ADR-088).
- **Recording.** A step needs to be recorded for each pipeline-level node the run passes: without it the replay cannot know the port that was taken (the context holds the result but not per step). This is a change of ADR-027's rule that only nodes of action definitions leave steps. The step has `definition_id` empty and the `stage_id` of the stage it sits in (or none outside one). `_groups` of the replay must skip such steps (today every step belongs to the group of the last Trigger) and the replay must take the next one by node id.
- **The check before publishing.** `_Checker.check_node` already looks at every setting of every node of every graph (references, secrets, the conditions of an If, `check_conditions`), so a reference in an If of a pipeline is judged by code that exists. What is missing is wiring: a used output without an edge, a branch node the line does not reach, a loop through pipeline-level nodes (`check_loops` knows only For Each and Repeat), two branches that lead to the same node, and, as a general gap, a stage the line does not reach.
- **Versions.** Pipeline versions store the nodes and edges generically (`graph/content.py`, `graph/versions.py`, `GraphRepository.restore` copies `stage_id` of any kind): nothing to change. No migration.
- **Dry run.** Nodes that write are skipped (`graph/effects.py`; the three kinds are `effect: none`), so If and Switch decide for real, and a Timer does not wait (`_timer` answers "would have waited N s" when `view.dry_run`). A dry run of a branch reads what the earlier actions produced; when that was made by a skipped write the node fails with the `SKIPPED_MARK` reason (a manual dry run) or ends the run as done (an observed run). Mocks (ADR-087) apply to nodes with `by_outcome` executors; If, Switch and Timer have none.

### 2.3 Where the value comes from

An action node reads references in its mapping (`input_values`): `bind_inputs` renders each text with `RunView.render`, which resolves `${node:ID.data.name}` against `RunContext` (`resolve` in `engine/context.py`). The same resolver serves any node that is given a `RunView`, so an If of a pipeline reads values the same way once the engine gives it the view (2.2). What an action exposes: when its definition declares inputs or outputs, `_run_action` calls `_place_result` after the walk, which records the placement under its own id with `data` = the values the Output node's declared outputs worked out (`build_outputs`). The reference is `${node:<action node id>.data.classification}`. The pipeline editor already offers these paths (`reference-completion.js`, `candidatesFor` with `contracts`, read from the version that runs, `graph/contract.py`), and the check already validates them against the contract (`check_placement_output`: `output_missing`, `placement_no_contract`). `NodeIndex.of_snapshot` lists the placements of pipelines by id.

What is **not** there and has to be added:

1. An action whose definition declares **no** inputs and no outputs leaves **no** entry in the context at all (`_run_action` returns before `_place_result`). A branch reads the result of an action only when the action declares an Output. The check says so (`placement_no_contract`) and must keep saying it for the If of a pipeline; nothing new is needed. (A node inside such an action can still be read by its id, or by its name when no other node has it, because the nodes of a definition record themselves in the run context; that reads the inside of the action and is not the way this decision offers.)
2. A branch node of a pipeline is not in `NodeIndex.by_id` (only `PLACEMENT_KINDS`, action and pipeline). The If would run, but a later node could not read `${node:<if id>.output}`; the check would accept the reference (an If `produces_result`) and the run would fail with "does not exist any more in the pipeline". Either the node joins the index by id (two lines and a test) or the check refuses the reference. This decision takes the first.
3. `${input.x}` at the top of a pipeline reads `context.inputs`, which hold the inputs given by a dry run (`_entry_inputs`); that is existing behaviour.

### 2.4 What a branch not taken looks like

- **Flow view and history.** A node the replay did not reach is drawn `not-run` and dimmed with the title "not run" (`execution/flow-view.js`, `execution/visit-model.js` `describe`). That is what a branch not taken is: no new state and no new word. `skipped` stays what it is (before the start entry, or a step a dry run skipped).
- **Stage status.** Stages on the branch that was not taken stay `pending` today. A run that is `done` with `pending` rows would read as "not finished"; the rows of the branches left behind should become `skipped` when the decision is taken (the engine knows the nodes that are reachable only through the port not taken). `failed` runs keep their `pending` rows as now (they were not reached because of the failure).
- **Steps.** Each pipeline-level node the run passes has a step with its port (`pass`, `not_pass`, `case_2`, `else`) and its `data` (`condition`, `matched`, `cases`); the trace shows them like the steps of a node in an action, without an action around them. How the trace page groups a step with no action is not established (2.8).
- **Card.** The card shows the stage and action the run is at (`stage_name`, `action_name`); the stage rows are not drawn in the browser.

### 2.5 What the editor needs

- **Kinds and menus.** The "+" menu of the pipeline editor is `addableIn("pipeline")` (kinds with that scope and `addable`); the "+" of a stage offers *Action* and *Guard* only (`#openStageAddMenu`). Inside a stage a line released on the canvas offers the action only (`kindsFor`).
- **Rules.** `node-types.js` mirrors the server rules (`canFeed` of `StageView`, `ActionView` and the base `NodeView`); the server has the last word. Both need the frame rule and the branch rules of 2.2.
- **Position.** A node with a `stage_id` is drawn in the body of its stage, moved with `clampInStage`, and the stage grows with `fitStage(stage, actionsOf(stage, nodes))`. `actionsOf` returns every node of the stage, so it already holds a branch node; `#persistPosition` and the connect plan test `kind === "action"` and must test "has a stage". A branch node cannot be moved from one frame to another (no `stage_id` in `NodeUpdate`); it is created where it belongs.
- **Labels.** Port labels (*Pass*, *Not pass*, *Case n*, *Else*) and captions are functions of the node (`switch_case_label`, `switch_summary`, ...) and work at any place; the stage frame needs enough height for a Switch (`switch_size`).
- **Guards.** `scopeTypeOf` in `editor/guards.js` returns a type for stages and actions only, so a branch node of a pipeline gets no shield; the manifests say `guardable: true`, which means "in an action definition". Whether a guard can be attached to such a node through the API is not established.
- **Dry-run, mapping tab, window.** The mapping places are derived from the types of the settings, not from kinds (`mapping-targets-model.js`), so the conditions of an If and the value of a Switch offer their places at pipeline level without a change. `availability-model.js` judges nothing for graphs with stages and stays so.

**Timer.** A Timer waits `seconds` (1 to 86 400) in the job of the run (`asyncio.sleep` in `_timer`). It reads nothing, waits for no event, and its wait is not stored: a restart ends the run as interrupted, a stop cancels the sleep, the run's time limit (when one is set) counts it, the card stays in processing. Inside an action it holds the place of that action in the weighted quota (ADR-128) while it waits; between actions and between stages it holds none, because the place ends with the action. At pipeline level it means exactly "wait N seconds before going on" and cannot mean anything else without a new kind of wait.

### 2.6 Merging and two branches that lead to the same node

The engine has one walk and no parallel branches. Two edges into one input are allowed by the data model today and by the walk: whichever branch the run took, it reaches the node and the node runs. Nothing is waited for, nothing is merged. What it costs is on the side of the **values**: after a merge a reference to the output of an action of one branch fails at run time ("has not run yet") when the other branch was taken. `_ancestors` in the check only asks whether the node is in front of the reader on some path (`node_not_before`); the editor's `availability-model.js`, which does tell "conditional", is switched off for graphs with stages. A real merge (two branches that carry data together, a join that waits for both) would need parallel walks, a rule for which value wins and a join node; it is not in scope. The one merge that is natural and needed: a pipeline has one Complete, so every branch that ends there ends in the same node.

### 2.7 Where the request does not fit the code

1. **"Inside a stage" is not a small step.** A stage holds actions and nothing else, in the data (`add_node`), in the chain (`kind == ACTION`), in the rules and in the editor. It is cheap in the engine (2.2) and in the data (no migration), but it needs a new frame rule on both sides.
2. **"Outside" is the expensive part.** The chain is a list: nine places read it (2.1) and assume one entry after another. A branch turns it into a graph.
3. **An unconnected port is not one thing today.** An action's *On Pass* without an edge fails the run; a stage's *End* without an edge ends the run as `done`. An unconnected Else "ends the run with a message" must choose between them (open decision 1).
4. **Not every action can be read.** Only an action with a contract has a result (2.3, point 1).
5. **The Complete is not walked** and exists once; "the engine's walk through Trigger, Stage, Action, Pipeline and Complete" is a walk through the first four, ending at the end of the chain.
6. **The stage status list is an API field**; the card window does not draw it (2.1).
7. **A Timer between stages waits for nothing but time**, and a wait that long is lost at a restart (2.5).

### 2.8 What could not be established

- Whether the execution trace page (`execution/`, `executions/`) copes with a step that has no action and no definition: I read the model of the flow view, not the rest of the trace page.
- Whether a guard can be attached to a pipeline-level node through the API (the editor does not offer it).
- The inner readers of the nine callers of `pipeline_chain` were read for what they do with the order; the guard handover (`_position`) takes `chain[at + 1]` as the next entry and needs a rule for a branch (2.1, 5.2). The assistant's graph tools (`assistant/tools_graph_edit.py`) create nodes through `add_node` and were not read for anything that assumes "stage members are actions".
- The Switch rework in progress: only its documented ports and result fields were used.
- Nothing was run end to end: no pipeline with a branch exists, so all statements about the engine are from reading the code and from the probe of the rules.

## 3. Decision Drivers

- The engine has one walk and one result per node; the smallest change that lets a pipeline route by a value is better than a new model.
- The kinds already exist, with settings, ports, results, captions, a check of their references, and an editor window: reuse them, do not build a second If.
- What is shown must be what ran (the flow replay, ADR-027): every route taken must be recorded.
- A stored pipeline must keep running as it is; no migration, no change for a pipeline without a branch node.
- A first version must be safe: every case that is not defined (no edge, a loop, a node that cannot be decided) ends with a clear message, not with a silent path.
- The inside of a stage is cheap and contained; the outside touches the shared chain. They should be shippable one after the other.

## 4. Considered Options

### Option A: the kinds become nodes of a pipeline; the engine routes (recommended)

If, Switch and (later) Timer get the scope `pipeline` in their manifests and a new manifest field says **where** in a pipeline they may sit (`stage`, `line`, or both), so the two places can be opened one after the other. The engine runs them with the executors that exist, records a step, and takes the edge of the port. Inside a stage `_run_actions` gets a second kind of target; outside, the chain becomes a graph. This is what 2.2 to 2.6 describe.

For: it is the model the editor and the user already know, routing by any value and by n ways (Switch), the same nodes and the same texts everywhere. Against: the largest change, and the outside part touches the chain.

### Option B: a condition on the action's On Pass (minimal)

The action node gets one setting (a tree of conditions, the type `conditions` of the If) and one more output, *Not pass*: after the action has passed, the engine evaluates the conditions with the same function and leaves by *On Pass* or by the new port. No new kind at pipeline level, no frame rule, no step recording (the action's own step could carry the port), the chain stays a list for routing inside a stage.

For: perhaps a third of Option A, only `_run_actions`, `ActionType`, one setting and one port. Against: it routes between actions only and by two ways; a Switch has no place; leaving a stage by a condition needs the same on the stage (a second setting), which is the chain problem again; the conditions UI is placed in the action node, which is a link to a definition, not a node with a window; a Timer cannot be offered. It is the answer to "a yes or no after an action" and nothing more.

### Option C: nothing new; route through the failure of an action

An action definition can end through its Output's *fail* input and its placement can use *If the action fails: Error output*, so *On Error* leads to another action. An If inside the definition decides which input of the Output is used.

For: possible today, no code. Against: it makes a decision look like a failure: the step and the action are failed, retries (*Retry on fail*) run the action again, the run's history says failed, `error_kind` and `data.error` are set, and only two ways exist. Not recommended; it is mentioned because users can do it now.

### Comparison

| | A | B | C |
|---|---|---|---|
| Routes between actions | yes, n ways | two ways | two ways, as a failure |
| Routes between stages | yes | only with a second setting on the stage | no |
| Switch and Timer at pipeline level | yes | no | no |
| Change to the chain, the status rows, the replay, the start targets | yes (outside part) | no | no |
| Migration | none | none | none |
| Risk | medium to high (outside) | low | none |

## 5. Decision

**Option A, in two places, opened one after the other, and Timer last.** Steps 1 and 2 are built (section 7); the Timer is step 3.

### 5.1 The kinds and the places

- The manifests of `if`, `switch` and `timer` get `pipeline` in `scopes` (they keep `action`) and a new manifest field `pipeline_places`, a list of `stage` and `line`. The server refuses to create a node in a place its kind does not list (`add_node`), and the editor offers a kind only in the places it lists. First `if` and `switch` get `[stage]`, then `[stage, line]`; `timer` gets `[stage, line]` with the last step. No other kind changes.
- `add_node` accepts a `stage_id` for a kind that lists `stage` and only for a stage of the same graph. A node cannot change its place after it is created (as an action cannot).
- The setting of the manifest is the contract of the kind; the engine never names a Switch case: it follows the port of the result and, for the check, asks the node type which ports are in use (`switch_case_used` today, whatever replaces it).

### 5.2 The rules of connection

Server (`node_types.py`, tested in `tests/test_graphs.py`) and editor (`node-types.js`) get the same rules:

1. **The frame rule.** An edge from a node of a stage goes only to a node of the same stage or to the `end` of that stage; an edge from a node outside a stage never goes to a node of a stage. The `start` of a stage goes to an action of that stage, as now.
2. **Inside a stage.** An action's `pass` and `error` may go to a branch node of its stage; a branch node's outputs go to an action of its stage, to another branch node of its stage, or to the `end` of its stage. A Timer has `out` only.
3. **Outside a stage.** `Stage.end`, a pipeline node's `out` and a branch node's outputs may go to a branch node outside a stage; a branch node's outputs go to a stage's `start`, a pipeline node, a Complete or another branch node outside a stage. The Trigger's `out` may go to a branch node outside a stage.
4. An output has one edge, an input may take several (unchanged).

### 5.3 The engine

**Inside a stage** (`_run_actions`): the loop holds a current node, an action or a branch node. A branch node is run by `_run_branch_node`, a new method shared with the outside: it builds the view with the frozen limits and the decimal separator (one helper, used also by `_walk_definition`), runs the executor, treats a failure by `_node_failed`, records the step, counts it against the step limit, and returns the port. The edge of that port is followed; a target that is an action, a branch node or the `end` of the stage is handled as today. A port without an edge ends the run as failed with the message `"NAME": the port "PORT" has no connection` (open decision 1). A run observed by the observe mode ends as done where a reference needs a skipped write (as in `_walk_definition`).

**Recording.** The step of a pipeline-level node has `definition_id` empty and `action_id` empty, the `stage_id` of its stage or none, the port, the result and the duration. `RunNodeResult` needs no new column. The flow replay takes such steps out of `_groups` and reads the next one by node id when it comes to a branch node.

**Outside a stage** (`_walk`, `pipeline_chain`):

- `pipeline_chain` returns the stages and pipeline nodes the line can reach through any path, each once, in the order of a walk from the Trigger that takes the ports of a branch node in the order of the node type (`pass` before `not_pass`, `case_1` to `case_6`, `else`). For a pipeline without a branch node the result is what it is today, so every caller of the list stays valid as a list of *places a run can be at*.
- A new function in `engine/chain.py` gives the node that follows an entry (the target of `end` or `out`); `_walk` becomes a loop over the current node instead of `for entry in chain[start:]`. A stage or pipeline node runs as now; a branch node is run by `_run_branch_node` and its port decides; a Complete or an open end of a stage, a pipeline node or a Timer ends the run as done, as now.
- `run_stages`: rows for every entry of the chain, all `pending`; when a decision is taken, the entries reachable only through the ports not taken become `skipped`. When a run starts at an entry later on, the entries that cannot be reached from it are marked as the start marks entries before it today (passed earlier or skipped).
- The run row keeps `stage_id` = the last stage or pipeline entry the run was in: a branch node is never stored as the place of a run (that would break `_execute`'s start index). A Timer between stages shows the stage before it.
- A loop in the line (a port that leads back to an earlier entry) is valid (decision 4 of 5.5) and a note in the check; the step limit stops a loop that does not end (see section 8 for how the walk counts).
- The guard handover (`_position`): when the target after the action is a branch node, no handover is offered (it returns "nothing follows"), instead of guessing the branch.
- The replay (`flow.py`): `_pipeline` walks by the edge after each entry and by the recorded step of each branch node; the entries not reached stay `not-run`.

**Reading values.** A branch node of a pipeline joins `NodeIndex.by_id`, so its `output` and `data` can be read by id (2.3, point 2).

### 5.4 The check

All entries are for pipelines only, are warnings unless stated, and use new codes next to the existing ones in `graph/preflight.py`:

- `branch_port_unconnected`: a used output of an If, a Switch (the used cases and Else) has no edge. The run ends there with a message; the entry says which port. (A Timer's `out` without an edge is an open end, as a stage's.)
- `branch_unreachable`: a branch node the line from the Trigger does not reach.
- `stage_unreachable`: a stage or pipeline node the line does not reach (new for stages; it closes the gap of 2.1).
- `pipeline_loop` (a note, not an error): the line leads back to an entry it has passed. A loop through pipeline-level nodes is valid (for example a branch that returns to the same node); the step limit stops one that does not end. It is no finding: it is a line of the `notes` of the check (see section 8).
- `branch_merge`: a stage, pipeline node or branch node that two branches lead to; not for the Complete (every branch may end there).
- The existing entries are kept: references are checked by `check_node`, a placement without a contract by `placement_no_contract`.

### 5.5 Decisions (items 1 to 4 and 8 are decided; the rest are the conservative defaults)

1. **What an unconnected port ends the run as.** Decided: **failed**, with the message above, as an *On Pass* without an edge does. The alternative is `done` with the message as note (as a stage's open end does, and as a question that waits does): quieter, but it reads as a success.
2. **Which unconnected ports.** Default: every port the run leaves by (not only Else): the If's *Not pass*, a Switch's Else and each used case.
3. **Merge.** Decided: allowed by the engine, a warning in the check. The alternative is an error (the first version then needs a copy of the node after the branches).
4. **Loops through pipeline-level nodes.** Decided: allowed, a note in the check (not an error), stopped by the step limit. The implementation must define the status rows of a stage that runs twice.
5. **Where a stage starts.** Default: the first node of a stage stays an action.
6. **Start at a stage behind a branch.** Default: allowed (it is a stage the run can reach). A reference to an action of the branch that was not walked fails at run time, as a start at a later stage does today.
7. **Reading the result of a branch node.** Default: yes, by id (5.3).
8. **A Timer between stages.** Decided: the same bounds as in an action (1 s to one day). The wait is held in the run, counts for the time limit, is lost at a restart and shows the stage before it. The alternative is a lower cap at pipeline level.
9. **Failing branch nodes.** Default: the setting *If the node fails* of the kind decides (stop, or the error output).
10. **Moving a branch node into or out of a stage.** Default: not offered; it is created in its place.

## 6. Consequences

**Becomes possible.** A pipeline routes by the result of an action (`classification`), between actions and between stages, with the same If and Switch as in an action, and waits with a Timer. Nothing changes for a pipeline without a branch node: the chain is the same list, the replay the same walk, no migration, no stored data changes.

**Becomes harder.** `pipeline_chain` stops being "the order" and becomes "the places"; every reader of it is touched (the nine callers of 2.1). The replay has a second source of truth for the path (the steps of branch nodes) and can drift from the engine more easily (ADR-027 accepts this; a test holds the two against each other). The check gains wiring entries that are new for pipelines (including `stage_unreachable`, which also reports pipelines that already exist and have an unreachable stage).

**Not decided and not built.** Real merging, parallel branches, loops through branch nodes (open decision 4), a Timer that waits for an event or a date, a persisted wait (a restart still interrupts a long Timer), guards on branch nodes of a pipeline, moving a node between frames.

### 6.1 Effort and risk by part

Estimates are for one person who knows the code, tests and handbook included; they are guesses, not measurements, and the plus-or-minus is about one half.

| Part | Effort | Risk | Why |
|---|---|---|---|
| Manifest field, scopes, `add_node` | S (0.5 day) | low | one field and one rule; goldens change (node kinds, node-types fixture) |
| Connection rules, server and editor | S to M (1 day) | low to medium | a new frame rule in two places; a mismatch is a refused line in the editor, not a wrong run |
| Engine inside a stage (`_run_branch_node`, `_run_actions`, view helper) | M (1 to 1.5 days) | medium | the view helper must be right (decimal separator, limits, observed runs); the step limit and failure modes must follow `_walk_definition` |
| Recording and replay of pipeline-level steps | M (1 day) | medium | the replay is a copy of the engine's rules; `_groups` and the trace page |
| Check entries | S to M (1 day) | low | patterns exist (`check_loops`), the reachability code is new |
| Editor inside a stage (menu, placement, rules, labels) | M (1.5 days) | medium | `"action"` is assumed in several places; stage growth; an end-to-end test |
| Chain as a graph, `_walk`, status rows, start targets, handover, dry-run places | L (2.5 to 3.5 days) | high | nine callers, the status semantics, the replay of a graph |
| Editor outside a stage ("+", line menu, flow view) | S to M (1 day) | low to medium | mostly rules and the menu once the inside works |
| Timer | S (0.5 to 1 day) | low | the executor, the dry-run text and the wait exist; the place and the rules are shared |
| Handbook and arc42 | S (0.5 day each step) | low | pages named in the header |

Order of risk: the outside part of the engine is the one that can break running pipelines (the chain is read by every start); it is built after the inside part has shipped, and `pipeline_chain` keeps returning the same list for a pipeline without a branch node.

### 6.2 Split into implementation steps

The steps are small enough to be merged one after the other. Each ends with a green narrow test run, regenerated goldens in a commit of their own, and the handbook pages it touches.

**Step 1: If and Switch between the actions of a stage.** Scope: the manifest field `pipeline_places` and `scopes` for `if` and `switch` (`[stage]`); `add_node` accepts a `stage_id` for a kind that lists `stage`; the frame rule and the inside rules in `node_types.py` and `node-types.js`; `_run_branch_node` and the extension of `_run_actions`; the view helper shared with `_walk_definition`; the recording of the step; the flow replay for the actions of a stage; the entries `branch_port_unconnected` and `branch_unreachable`; the editor (the "+" of a stage offers *If* and *Switch*, a line released inside a stage offers them, `"action"` assumptions of `connect-plan.js`, `editor.js` and the canvas generalised to "has a stage"); a branch node joins `NodeIndex.by_id`. No change to `pipeline_chain`, the status rows or the start. Tests: `tests/test_graphs.py` (frame rule, inside rules, each refused line), `tests/test_branching.py` (a pipeline with an If and a Switch between two actions, each port, a port without an edge, a failing node, a dry run, an observed run) and `tests/test_run_limits.py` (the step limit through a branch node), `tests/test_execution_flow.py` (the replay of the same runs), `tests/test_preflight.py` (the new entries), `tests/js/node-types.test.mjs` and `connect-plan.test.mjs`, one browser test (build the pipeline, run it, see the dimmed branch). Goldens: node kinds, node-types fixture, assets; routes none. Handbook: `node-if`, `node-switch`, `pipelines-order`, `pipelines-nodes`, `graph-editor-connections`, `execution-trace-steps`.

**Step 2: If and Switch between the stages.** Scope: `[stage, line]`; the rules of 5.2 outside a stage; `pipeline_chain` as the places a run can reach, the function for the node after an entry, `_walk` as a loop over the current node; the status rows (all `pending`, `skipped` for the branches left behind, start behind a branch); the run row keeps the last stage; the guard handover rule; the dry-run places and the start targets; `GET .../stages`; the replay of a graph; the entries `stage_unreachable`, `pipeline_loop`, `branch_merge`; the editor's "+" menu and the line menu offer the kinds on the line; a Complete reached from several branches. Tests: `tests/test_chain.py` (the places of a graph, loops, the Complete), `tests/test_branching.py` (each port outside a stage, a port without an edge, a branch into a called pipeline, a start behind a branch, a run that ends at the Complete from two branches), `tests/test_execution_flow.py`, `tests/test_dry_run.py`, `tests/test_preflight.py`, `tests/test_graphs.py`, JS tests, one browser test. Goldens: node kinds, assets; routes only if a response schema changes. Handbook: `pipelines-order`, `pipelines-editor`, `pipelines-dry-run`, `pipelines-mistakes`, `lookup/lookup-node-index`; arc42 05.06 and 06.06; ADR-168 becomes Accepted with the relation lines to ADR-013 and ADR-027.

**Step 3: Timer in a pipeline.** Scope: `timer` gets `scopes` and `pipeline_places` `[stage, line]`; nothing in the engine changes except that a Timer's `out` without an edge is an open end (as a stage's end) and the step shows the wait; the dry-run text; the editor offers it in both places. Tests: `tests/test_branching.py` and `tests/test_run_lifecycle_matrix.py` (a Timer between two actions and between two stages, a stop during the wait, a dry run), the JS and browser tests of the menus. Handbook: `node-timer`, `pipelines-order`.

**Dependencies.** Step 2 needs step 1; step 3 needs step 1 and, for the place between stages, step 2. The Switch rework must be merged, or its ports and result fields stay as documented in `switch.yaml`, before step 1 is finished.

## 7. Implementation notes (step 1)

Step 1 is built: an If and a Switch between the actions of a stage. What the code showed while building it:

**What section 2 and 5 said and the code confirmed.** The step of a branch node in a stage is recorded without `definition_id` and `action_id` and with the `stage_id` of its stage, counts against `walk.step()`, and joins `NodeIndex.by_id`, so `${node:<id>.output}` of an If or a Switch reads. A port without a connection fails the run with `"NAME": the port "TEXT" has no connection`, where TEXT is the label the editor shows (`Pass`, `Case 2 (Gold)`). The setting *If the node fails* of the kind decides a failing If or Switch (`_node_failed`). A guard cannot be attached to such a node: the scope types of a guard in a pipeline are `pipeline`, `stage` and `action`, and the editor offers no shield for another kind. The guard handover `_position` returns "nothing follows" before a branch node. The stage rows (`run_stages`) and `pipeline_chain` are unchanged; a loop back to the first action inside a stage keeps the stage `running`.

**Where the text was wrong or silent.**

- 6.2 names `scopes` `[stage]`. `scopes` lists editors (`action`, `pipeline`); the place is the new field `pipeline_places`. The manifests of `if` and `switch` have `scopes: [action, pipeline]` and `pipeline_places: [stage]`, and the main menu of the pipeline editor lists only kinds whose places include `line`.
- The frame rule has two halves in the base `connect_error`: a node of a stage may reach only nodes of its stage and its end (`INSIDE_FRAME`), and a node outside a stage may not reach a node inside one (`OUTSIDE_FRAME`). The action type needed one more case, a branch node of its own stage as target. The old message of an action ("An action connects to actions of its stage or to the stage end") and its row in `graph-editor-connections` changed with it.
- The replay (`flow.py`) and the neighbour lookup (`neighbours.py`, `_visit_steps`) both assumed that a step belongs to an action visit; each needed a change for a step with no action around it. The flow page of the editor (`visit-model.js`, `stepsOf`) did too.
- The assistant tool that adds a node to a stage placed only actions inside the frame of the stage; it now places every node of a stage there.
- The editor knew an action as "the node that has a stage" in many places (`connect-plan.js`, the move of a node, the paste, the "+" of a stage); these ask for "has a stage" now. A paste of an If that was not in a stage is left out.
- The step of a branch node in a stage has a `stage_name` and no `action_name`.

**Decided while building.**

- A Switch with the fallback *None* ends the **stage** as passed (the text said "the action ends here", which has no meaning without an action); the run continues with the next entry of the chain. The text of the note of the step is unchanged.
- `branch_port_unconnected` does not name the `fail` port: it is switched on by a setting, and an unconnected error output ends the run like any other failing node.
- On a failure of a branch node the run row keeps the previous action as its place, so a restart from that place runs that action again.

**Known limit.** For a failure at a branch node of a stage, the neighbour lookup (`neighbours._current_visit`) names the last action visit, not the branch node.

**Not built in step 1.** `pipeline_chain`, the places between stages, the status rows for branches, the check entries `stage_unreachable`, `pipeline_loop` and `branch_merge` and the Timer: the first three parts and the check entries are step 2 (section 8), the Timer is step 3.

## 8. Implementation notes (step 2)

Step 2 is built: an If and a Switch on the line between the stages. What the code showed while building it:

**What the text said and the code confirmed.** `pipeline_chain` stays a list of the places a run can be at; of its nine readers only the walk, the start, the status rows, the guard handover, the replay and the check needed a change. The run row keeps the last stage or pipeline node, never a branch node. A step of a pipeline-level branch node has no definition, no action and no stage. The existing rules of connection already allowed what 5.2 asks outside a stage (a stage's `end`, the Trigger and a pipeline node may feed a branch node, a branch node feeds a stage's `start`, a pipeline node, a Complete and another branch node), and refuse the rest through the frame rule of step 1; step 2 only adds the place `line` to the two manifests and tests every rule. The editor needed no change beyond the data: `addableIn("pipeline")` and `kindsFor` already read `pipeline_places`, so the `+` menu and a line released outside a stage offer both kinds as soon as they list `line`.

**Where the text was wrong or silent.**

- **Nine callers.** `pick_start`, `check_start`, `GET .../stages`, the stage pickers of the cards, `placements_of_action` (the places of a dry run) and `locate` read the list as places and needed no change. The ones that assumed an order were `_walk` (the loop), `_start_run` (the rows: `i >= index`), `_position` (the handover: `chain[at + 1]`) and the replay (`chain[start:]`); the walk's own start index (`next(i for i, e in enumerate(chain) ...)` in `_execute`) is gone, the walk is given the id of the entry.
- **A start that names no stage.** The text did not see that the first place of a pipeline is no longer where a start begins: when an If or a Switch follows the Trigger the default start begins at the Trigger. `starts_at_trigger` (in `engine/targets.py`) decides it; the run row, the execution and the card's remembered target hold no stage until the first stage is entered (`resolve_target` answers `None`), and the first action takes no place in the weighted quota at the start (it takes it when it begins, as every later action does). A restart or a handover has no stage to go to there: the handover offers nothing.
- **The step count.** 5.3 said "the walk counts a step for every entry". It counts none today, and counting one would change the limit of every existing pipeline. The walk counts a step for each branch node it runs, as inside a stage; a loop needs a decision on it (see below), so every lap counts at least one.
- **A loop and the walk without a branch node.** A line without a branch node is cut where it comes back (a stage that was run, or that lies before the start entry): nothing changes for it. With a branch node a node may run again when a decision was taken since it last ran (`LoopRule`, shared by the engine and the replay); a way back with no decision on it never ends and stops the walk as before. The step limit ends a loop that does not end.
- **The rows of a stage that runs twice.** One row for each place. It is `running` each time the stage is entered and `passed` when it is left; a stage that ran before and is `passed` is not touched when a branch leaves it behind (`skipped` is only written over `pending`).
- **The rows of the branches left behind.** When a branch node of the outermost pipeline decides, the entries that only the outputs not taken lead to become `skipped`; an entry that the taken output leads to as well stays `pending`. A run that ends `failed` keeps its `pending` rows. A Switch that ends the run (fallback None) marks every entry behind it `skipped`. At a start, the entries the line cannot lead to from the start entry are marked as before the start (`passed` when the run before passed them, else `skipped`).
- **A failure at a branch node.** `_fail` marked the row of the last entry as failed. For a failure at a branch node the stage before it passed, so no row says failed (`_Walk.at_branch`); a failure inside a called pipeline still fails the pipeline node's row.
- **The step of a node outside a stage.** `_record` took the stage of the step from `walk.stage_id`, which is the last stage entered; it is the stage of the node itself now (none on the line).
- **The note of the check.** The check knows the levels `error` and `warning`, and every finding must be acknowledged to publish. `pipeline_loop` is an entry of the `notes` of the check (`GET .../check`, field `notes`: what is no finding and needs no acknowledgement), not a finding. The editor does not draw `notes` yet.
- **`stage_unreachable` reports pipelines that exist.** A stage or a pipeline node no line leads to is a warning now; before, only a start at it said so.
- **A merge** is a node that more than one connection of the line leads to (two outputs of one branch node count); a way back is no merge, and the Complete is not on the line, so it is exempt without a rule.
- **`dry_run` quirk, not changed.** `_start_run` reads `run.dry_run` of the row before it is written for the new run, so a dry run that follows a real one remembers its passed stages and one that follows a dry run does not. It is as before and the rows of a pipeline without a branch node are held by a test.

**Decided while building.**

- A Switch with the fallback *None* on the line ends the run as `done` at the Switch. The run row keeps the last stage, the stages behind it are `skipped`, and the note of the run says `"NAME": no rule held and the fallback is None, so the run ends here`; the step of the Switch keeps its own reason ("... the action ends here"). Inside a called pipeline the called pipeline ends and the node that called it passes.
- A start at a stage behind a branch is a start at that stage: the branch node does not run, and a reference to an action of the way that was not walked fails at run time, as a start at a later stage does.
- The error output of a branch node on the line (*If the node fails: Error output*) is one of the outputs the line may lead on by; an unconnected one ends the run as failed.

**Known limits.** For a failure at a branch node the neighbour lookup (`neighbours._current_visit`) names the last action visit, not the branch node, in a stage and on the line. The editor does not draw the `notes` of the check, so a loop is told only by the API and the assistant's check. Moving a node between the line and a stage is not offered.

**Not built (step 3).** The Timer in a pipeline: see section 9.

## 9. Implementation notes (step 3)

Step 3 is built: a Timer between the actions of a stage and on the line between the stages. The manifest (`timer.yaml`) has the scopes `action` and `pipeline` and the places `stage` and `line`; the frame rules, `add_node`, the walk inside a stage, the walk of the line, the step, the replay and the editor read the places, so the Timer needed no code of its own for them. What the code showed while building it:

**What the text said and the code confirmed.** A Timer in a stage is run by `_run_branch_node` with the executor it has in an action (`_timer`), counts a step against the limit and leaves a step without a definition and without an action; between the stages the step has no stage and the run row keeps the stage before it. A dry run does not wait, as in an action: the same executor says `Dry run: would have waited N s` and keeps the seconds in `data.skipped_seconds`, in both places. The wait counts for the time limit of the run (the job is cancelled by the limit, and `asyncio.sleep` ends at once), a stop and the emergency stop end it at once, and a restart interrupts the run, as it does for a Timer in an action. A Timer between actions or stages holds no place of the weighted quota: only `_admit` takes one, and it runs before an action only. `branching.py`, the frame rule and the connection rules needed no change: a Timer is fed and feeds as an If does, and has the one output `out`.

**Where the text was wrong or silent.**

- 6.2 says that nothing in the engine changes except the open end. Four places read "a branch node" as "a node that decides" and needed the difference: the loop rule (`LoopRule.decide`, `Line.has_branch`, `Line.shape`), the check of a port without a connection (`check_branches`), the walk inside a stage and the walk of the line (a port without an edge fails the run), and the replay (`flow.py`, the same two places). A Timer decides nothing: counted as a decision, a way round that only a Timer lies on would have been walked again and again with a wait each time until the step limit, where a line without a decision stops where it comes back. `chain.decides` says which nodes decide (those that leave by something other than `out`), and `chain.open_end` says which output may stay unconnected. `is_branch` still means "a node of the line that is not a stage or a pipeline node" and includes the Timer.
- 6.2 names `scopes` `[stage, line]`; `scopes` lists editors and the places are `pipeline_places` (as in step 1).
- **What an open `out` does.** Inside a stage the stage ends as passed and the run goes on with what the End of the stage leads to (as a Switch whose fallback is None does); on the line the walk ends and the run is `done` (as a stage whose End has no connection), with no note. It is the one output of a node of a pipeline that may stay unconnected: an action's *On Pass* and every output of an If or a Switch still fail the run. The check does not warn about it (`branch_port_unconnected` skips `out`).
- "The step shows the wait": the step of a Timer had no text in a real run and no duration field: the read model of a step has `started_at` and `finished_at`, and they span the wait. A real wait now says `Waited N s` in the `reason` of the step, also in an action, as the dry run says how long it would have.
- "The node's own failure setting decides what a failure does" applies to the If and the Switch, which have *If the node fails*. The Timer has no such setting and cannot fail; a stop cancels it and the run ends as stopped.
- A guard cannot be attached to a Timer of a pipeline, as for an If; the handover after an action offers nothing where a Timer follows (the branch is not guessed), and where a Timer follows a stage.
- A Timer as the first node after the Trigger makes the run begin at the Trigger (`starts_at_trigger`), as an If does, so the wait happens before the first stage.

**Decided while building.**

- The Timer keeps the bounds of an action (1 to 86400 seconds); no lower cap at pipeline level.
- A Timer cannot be moved between a stage and the line (as step 1 and 2); it is made where it belongs.
- The editor needed no code: `addableIn("pipeline")`, `addableInStage()` and `kindsFor` read `pipeline_places`. The tests of the menus that listed the kinds of the places now list the Timer.

**Known limits.** A wait is not stored: a restart ends a run that waits (the handbook says so); a Timer that waits for an event or a date, parallel branches and a wait that survives a restart are not built. The neighbour lookup names the last action visit for a failure at a Timer, as for an If.
