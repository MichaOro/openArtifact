# ADR-152: The Mapping tab shows the references between nodes as lines

**Status:** Accepted  
**Date:** 2026-12-08  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** —  
**Amended by:** [ADR-158](158-in-the-mapping-tab-the-flow-is-inert-and-a-line-can-be-read.md) (the connections of the flow are inert in Mapping; a line can be selected and read; the lines run behind the cards), [ADR-159](159-a-mapping-is-removed-in-the-mapping-tab-and-the-change-can-be-undone.md) (a reference can be removed from the details; Undo and Redo of mapping changes), [ADR-160](160-a-mapping-is-made-in-the-mapping-tab-with-an-anchor-a-drag-and-a-picker.md) (a mapping is made with an anchor, a drag and a picker), [ADR-162](162-the-mapping-tab-tells-a-broken-reference-from-one-that-does-not-fit.md) (a broken reference is marked at the node that holds it, one that does not fit is drawn another way), [ADR-169](169-the-mapping-tab-in-the-pipeline-editor.md) (the pipeline editor has the same tabs, the places of an action or pipeline node, and the words for the outputs of a placement), [ADR-181](181-the-lines-of-the-mapping-tab-run-round-the-cards.md) (a line has a place of its own on a side, goes round the cards and has its label placed by a rule; the line pointed at stands out)  
**Implemented in:** `openartifact/static/js/editor/mapping-lines-model.js` (`mappingOf`, `referencesOf`, `parseReference`, `textsOf`, `labelOf`), `view-tabs.js` (`ViewTabs`, `announcementOf`), `canvas.js` (`setMapping`, `#drawMapping`, `#describeMapping`), `geometry.js` (`mappingPath`), `edge-kinds.js` (the row `mapping`), `editor.js`, `openartifact/static/js/components/tabs.js` (tabs that name one panel), `openartifact/templates/graph_editor.html`, `openartifact/static/css/editor.css`, `execution.css`, `tokens.css` (`--node-idle-opacity`, `--node-idle-filter`), `openartifact/i18n/locales/*.json` (`editor.view_tabs.*`), `tests/js/fixtures/reference-grammar.json`; no migration, no new route  
**Affected chapters:** [UI catalog](../../guides/ui-catalog.md)

Builds on [ADR-147](147-the-mapping-explorer-lists-what-a-mapping-can-take.md) and [ADR-151](151-the-explorer-says-when-a-value-is-there.md): the explorer lists what a mapping can take, this shows what the nodes of a graph already take from each other. It changes neither of them.

## 1. Context

A mapping is a reference in a field of a node, such as `${node:Body.data.x}`. Reading a graph, a user has to open every node to learn which node takes data from which: the connections of the
canvas show the order in which the nodes run, not where their data comes from. The two are different things, and a graph often has a reference that reaches over several nodes.

## 2. Decision

**Two tabs in the header of the action editor.** *Definition* is the editor as it was. *Mapping* shows the same nodes in the same places with the references between them drawn as lines. They are the shared tabs
(`tabs.js`: `tablist`, `tab`, `tabpanel`, `aria-selected`, Left and Right, Home and End); the canvas is the panel of both, so the shared component now keeps a panel shown when the tabs name the same one. The tabs
stand in the middle of the bar and add no toolbar icon. The pipeline editor has no tabs and is not changed. **The tab is not stored**: not in the browser's storage, not in the address; the editor
opens on Definition every time, as the explorer is closed whenever the view is entered. A change of tab is said politely to a screen reader (a status line with the view and, for Mapping, the number of lines).

**The lines are derived, never stored, and read from the data the engine reads.** `mappingOf(nodes)` reads the texts of the settings of every node (`textsOf`: every text however deep, a list, an object such as the
tree of conditions, the rows of Edit Fields, the inputs of an agent; the mirror of `texts_of` of `engine/context.py`, the walk the check and the engine use) and splits each with `referencesOf` / `parseReference`, the mirror
of `references_in` / `parse`. There is no second parser in spirit: the grammar is the server's, and it cannot drift because both sides run the same cases. `tests/js/fixtures/reference-grammar.json` holds
them (every kind of reference, and the spellings the server refuses); `tests/test_reference_grammar_mirror.py` checks `references_in` against the file and `tests/js/mapping-lines-model.test.mjs` checks the editor against it,
the way the loop branches of [ADR-121](121-for-each-as-a-branch-with-a-back-edge.md) are held equal. The model runs once for each change of the graph (`Canvas.sync`), not for each frame; the geometry of a line is worked out in each frame like that of a connection,
so a line follows a card that is dragged.

**Which references count.** A reference counts only when it names a node of this graph: `${node:ID...}` as the editor stores it, and, as the engine also reads them, `${node.KEY...}` and `${(Name)...}`
when exactly one node has that key (two nodes with it are ambiguous for the engine and make no line). `card`, `input`, `now`, `loop` and `var` have no node as their source: no line, and they do not
connect a node. A reference to a node that is not in the graph, a malformed one, the readable form of a name that stands for no node, and a reference of a node to itself make no line (the check
reports the first three). **A node is connected** when it is on at least one line, as the node that is addressed or as the node that uses it; no other rule.

**Arrow and label.** The arrow goes the way the data goes: from the addressed node (the target of the reference) to the node whose field holds it (the caller). The label is the last segment of the path (`x` for
`data.x`, the field for `output`, the file name for `file:out/report.md`). Several references of the same pair make one line whose label lists the segments once each (`x, y`), cut at 24 characters (`x, y, +2`); the
tooltip lists every complete reference with the names the editor shows. The two lines of a pair that address each other are two lines.

**A line is not a connection.** It is the row `mapping` of the table of edge kinds (`edge-kinds.js`: an arrow, no line style, nothing hangs on a node) drawn between two cards at the middle of the sides that face
each other (`mappingPath`), a little to the right of its way so that it does not lie on the connection of the flow that joins the same two cards. It is dotted, so it is told from a connection by more than its colour,
and it carries the label in a pill. It is no `.ge-edge`: nothing selects it, restyles it or deletes it. Only the free part of the canvas takes the pointer (for the tooltip), never a card, and the connections of the flow lie above it.

**Grey is a look, not a rule.** In Mapping a card with no mapping has the look of a card that has not run (ADR-148): faded and grey, by the same two tokens (`--node-idle-opacity`, `--node-idle-filter`, which
`execution.css` now reads too, so the two cannot differ); it is clear again under the pointer, in focus and selected. Every card stays fully usable in both tabs: select, move, open, menu. The connections of the flow stay and are muted. A
stage is not greyed.

**The lines are not the only carrier.** In Mapping each card has an accessible description: *mapped with: Agent, Body*, or *not mapped with another node*. Its name does not change.

## 3. Consequences

- The explorer is unchanged and may stay open in both tabs; the availability model and the catalogue are not touched.
- A change of the grammar of a reference has to change the shared fixture, which fails the other side until it is followed.
- A reference by the readable name that the editor shows but stores as an id is found because the store holds the id; a text typed with a name that stands for no node is left as written and has no line, as the check says.
- The nodes of other graphs are not in the picture: a reference to a node of another graph has no line here, although the engine might resolve it by name.
- Not built, left for a later step: drawing a line between two nodes, deleting one, writing a reference into a field, a popup to choose a value and a field, `var.*` as a connection, and the same tabs in the pipeline editor.

## Update (2026-12-08): the flow is inert in Mapping, a line can be read

[ADR-158](158-in-the-mapping-tab-the-flow-is-inert-and-a-line-can-be-read.md) changes three sentences of the decision above: the pins and the connections of the flow take no pointer in Mapping (the cards stay usable), a line can be selected
and its references read (it is no longer true that nothing selects it), and the lines run behind the cards, with the label on a free stretch, instead of showing pale over them. The group of a line is `ge-mapline`. The list under "Not built" shrinks by the reading of a line.
[ADR-159](159-a-mapping-is-removed-in-the-mapping-tab-and-the-change-can-be-undone.md) adds removing one reference from the details of a line, with Undo and Redo for the changes made in the Mapping tab.
[ADR-160](160-a-mapping-is-made-in-the-mapping-tab-with-an-anchor-a-drag-and-a-picker.md) adds making a mapping: an anchor on each node that leaves a value, a drag to another node (or the key M, or an entry of the node's menu) and a picker that chooses the value and the place. The list under "Not built" shrinks by drawing a line and by the popup to choose a value and a field.
[ADR-162](162-the-mapping-tab-tells-a-broken-reference-from-one-that-does-not-fit.md) says when a mapping is wrong: a reference to a node that cannot be found, which makes no line, is marked at the node that holds it, and a line whose value is not there any more is drawn as one that does not fit. The list under "Not built" shrinks by the states of a broken or unfitting mapping.

## Update (2026-12-09): the pipeline editor has the same tabs

[ADR-169](169-the-mapping-tab-in-the-pipeline-editor.md) builds the item of the list under "Not built" that says "the same tabs in the pipeline editor": the editor of a pipeline has the tabs *Definition* and *Mapping* with the same behaviour (the template was the only part bound to an action), and what is added for a pipeline (the places of the inputs of a placement, the verdicts of a placement) is in that ADR. The sentence of the decision that the tab is for an action only is no longer true. The tab judges data only in a pipeline too; the order marks of ADR-169 (step 5) are not built.
