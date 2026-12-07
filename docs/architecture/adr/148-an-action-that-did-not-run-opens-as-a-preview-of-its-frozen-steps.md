# ADR-148: An action that did not run opens as a preview of its frozen steps

**Status:** Accepted  
**Date:** 2026-12-07  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-027](027-execution-flow-by-replay-over-the-frozen-snapshot.md) (what the flow page can open)  
**Amended by:** —  
**Implemented in:** `openartifact/static/js/execution/visit-model.js` (`FlowModel.previewOf`, the text index of `FlowModel.visit`, the flag `preview` of `describe`), `openartifact/static/js/execution/flow-page.js` (`activate`, `#visitFromUrl`, `#url`), `openartifact/static/js/execution/flow-panel.js` (the button *Open action (not run)*), `openartifact/static/js/execution/flow-view.js` (the name of a node that can be opened), `openartifact/static/css/execution.css` (grey for a node that did not run); no change of the API, no migration  
**Affected chapters:** [Execution history](../../guides/execution-history.md)

## 1. Context

The flow page of an execution draws the frozen graph of the pipeline and lets the user open every action or called pipeline that was entered. What can be opened is
what has a *visit*: the server (ADR-027) makes a visit only for an action or pipeline the run went into. An action that did not run has none, so its node is drawn
faded and a click does nothing: not an action after one that failed or was stopped, not one on a branch that was not taken, not one in a stage in front of *Start at
stage*, and not the next action while the run is still at the first. The user could not read what such an action would do, although the whole definition is in the
snapshot of the execution (`graphs[<definition id>]`).

The same page also drew a node that did not run in a way that depended on what the node was: the faded, dashed look keeps the colour of the kind of the node, so a
neutral node looked grey and an action looked tinted.

## 2. Decision

**A preview is a stand-in visit made by the page.** For a node of the kind action or pipeline that has a definition in `flow.graphs` and was not entered from (no visit
has it as `entered_via`), `FlowModel.previewOf(visit, nodeId)` makes a visit of that definition: `graph_id` the definition, `parent` the visit holding the node,
`entered_via` the node, `level` one deeper, no nodes, no edges, no skipped nodes, no steps, `outcome` null, and `preview: true`. Every node of it is therefore
*not run*, and the page shows it with the code it already has: the canvas, the path (*Nothing ran in this pass*), the breadcrumb (the stage and the name of the action), the
panel with the chip *Not run*. A preview inside a preview works (an action of a previewed pipeline, a pipeline called inside it).

**It is not a visit of the run.** It is not in `visits`, `children()` or `passes()`. The states of the parent (`describe`) and the end of the run (`runFailure`, the
failure texts) are computed from the real visits and stay as they were. The agent rounds and the tool calls heard live belong to the run, not to a definition that
did not run: a preview ignores them (the same definition may be running in another action).

**The API is unchanged.** A test keeps it so: the flow of a run that stopped in the first action lists no visit for the second. The alternative, a field `entered: false`
or a visit per node of the pipeline on the server, changes the response, the schema and every test that counts visits, and a preview needs nothing the page does not
already have. It stays on the client.

**Where it can be opened.** A node that did not run or was skipped and can be previewed says so: the class `has-child` (the pointer), the name *`<kind>: <name>`, not run,
Enter opens it* (the name of a node for a screen reader), a click or Enter on the node, and in the panel the button *Open action (not run)* (*Open pipeline (not run)* for a
called pipeline; *Aktion öffnen (nicht gelaufen)* in German) next to the note that the node did not run. A node that was entered keeps the button *Open*. A node with no
definition, or whose definition is not in the snapshot, cannot be opened.

**The place is in the address.** A visit of the run is `?visit=<index>` as before. A preview is `?visit=<index of the visit it starts from>&via=<node id>`, with one more
`via` for each preview opened from a preview. The index of a preview is the text `<index>><node>[><node>...]` (`FlowModel.visit` accepts it, a number still names a visit of
the run), so a reload, a shared link and the Back button find it again, and no address names an index past the end of `visits`. If the node has run in the meantime (the
run went on while the page was open), the same address leads to the visit that was entered from it; if the node cannot be found, to the visit it started from. *Up* and the
breadcrumb lead to the parent, with the node selected.

**A node that did not run looks the same everywhere.** `is-dim` (faded, dashed) was the only look, but it kept the hue of the kind of node. Now a node in the state *not run*
or *skipped* is also `filter: grayscale(1)`, whatever its kind: grey, with the word *Not run* (or *Skipped*) in its name and its tooltip. A tool node an agent used keeps its
green, red or working look; a node a dry run skipped keeps the look of one that ran (ADR-086, addendum 3).

## 3. Consequences

- Every action and pipeline of an execution can be read, also while the run is at the first action and after it has ended. What the preview shows is the definition as it
  was frozen with the execution, not the current one.
- The preview says nothing of why the action did not run (no *not run because X failed*); that is a separate decision.
- A register another distribution adds to the panel (`execution-flow.panels`) receives the preview as `visit` (with `preview: true` and a text `index`); a module that
  reads `visit.index` as a number has to look at `preview` first.
- A skipped action in a stage in front of *Start at stage* is now openable too; its name says so.
