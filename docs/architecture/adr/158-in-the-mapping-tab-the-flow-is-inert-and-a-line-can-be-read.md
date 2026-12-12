# ADR-158: In the Mapping tab the connections of the flow are inert and a mapping line can be selected and read

**Status:** Accepted  
**Date:** 2026-12-08  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-152](152-the-mapping-tab-shows-the-references-as-lines.md) (the cards are no longer "fully usable" as to the flow; a line can be selected; the lines run behind the cards)  
**Amended by:** [ADR-159](159-a-mapping-is-removed-in-the-mapping-tab-and-the-change-can-be-undone.md) (the details have a Remove button on each row, and there is a history of mapping changes), [ADR-160](160-a-mapping-is-made-in-the-mapping-tab-with-an-anchor-a-drag-and-a-picker.md) (a mapping is made with an anchor, a drag and a picker), [ADR-162](162-the-mapping-tab-tells-a-broken-reference-from-one-that-does-not-fit.md) (a broken reference is marked at the node that holds it, one that does not fit is drawn another way), [ADR-181](181-the-lines-of-the-mapping-tab-run-round-the-cards.md) (the lines run behind the cards only as the last way, `is-fallback`; a label beside its line takes the pointer)  
**Implemented in:** `openartifact/static/js/editor/canvas.js` (`setMapping`, `#drawMapping`, `#placeDetails`, `#onPointerDown`, `#onLineKey`), `mapping-details.js` (`detailsOf`, `lineLabel`, `MappingDetails`), `mapping-lines-model.js` (`occurrencesOf`, `referencesOf` with `index`, the lines carry their `occurrences`), `edge-cover.js` (`overlaps`), `edge-pill.js` (`pillWidth`, the place of a pill), `editor.js` (the guard of Delete), `openartifact/static/css/editor.css`, `openartifact/i18n/locales/*.json` (`editor.mapping_lines.*`), `tests/js/mapping-lines-model.test.mjs`, `tests/js/mapping-details.test.mjs`, `tests/js/edge-cover.test.mjs`, `tests/e2e/test_mapping_tab.py`; no migration, no route  
**Affected chapters:** [UI catalog](../../guides/ui-catalog.md)

Builds on [ADR-152](152-the-mapping-tab-shows-the-references-as-lines.md), which draws the lines and says nothing may select them.

## 1. Context

*Definition* and *Mapping* are two views of one graph with two different subjects: the order in which the nodes run, and where their data comes from. ADR-152 let every card stay fully usable in both, which also left the pins and the connections of the flow live in Mapping:
a press on a pin started a connection, a press on a connection selected it and Delete removed it, in the view that is about something else. A line, on the other hand, could only be looked at: nothing selected it, so the
complete references and the place of each one could only be found by opening every node. Under the cards a line was drawn pale, which still ran over what the card says.

## 2. Decision

**The flow is inert in Mapping.** The ports of the nodes and the connections of the flow stay on the canvas as a muted picture (the connections were muted already, the ports are now too) and take no pointer: the stylesheet gives them
`pointer-events: none` while the canvas is in the Mapping view, and the pointer handling of the canvas has the same guard (a press on a port or on a connection is treated as a press on what is under it), so a press that reaches them by another way does
nothing. A connection that was selected in Definition is not selected in Mapping (switching the view lets it go), the bar of a connection is not shown, and Delete and Backspace remove no connection there. In Definition nothing changes. The
cards stay usable in both views: select, move, open, menu, the explorer.

**A line can be selected** by a press (mouse, pen, touch: the same pointer event, so a tap needs no hover) or by Enter or Space on the line, which is a focusable `role="button"` group with an accessible name (from where to where, the label, how many
references; the layer of the lines is no longer hidden from assistive technology while Mapping is shown). The selection is the canvas's `{type: "mapping", id}` with the id `from>to` that the line model makes; it is painted with `is-selected`, and survives a
redraw: the lines are drawn again after every change (a card moved, a setting saved, the graph loaded again), the selected line is found by its id and the focus goes back to the group that had it. A line whose last reference goes is gone and so is
its selection; selecting a card or the empty canvas, Escape, or leaving the tab ends it. The hit area is a stroke of 24 screen pixels along the line: the world is scaled by the zoom, so the width is `24px` times the inverse zoom the canvas already
sets (`--ge-inverse-zoom`); it is clipped to the free part of the canvas like the line, so a press on a card still reaches the card. Hover thickens the line; the native tooltip (`<title>`) lists the complete references, as before.

**The details are pinned and read only.** The selected line shows a panel next to its label, in screen pixels (a child of the viewport, placed again after a redraw and a move or zoom of the view and kept inside it): the title *From → To* and
one row for every **occurrence** of a reference of the line, repeats included: the reference as the editor shows it (the names of the nodes, never ids) and where it sits (*in Node, setting Setting*, the setting by the label of its kind). It is a live
region, so a screen reader hears what the line holds when it is selected, and its only button closes it. It has no Edit and no Remove: nothing in this step writes a setting, and there is no history.

**The lines run behind the cards.** The pale copy of a line under a card is not drawn: a line is drawn only where no card is. The label moves from the middle of the line to a free stretch of it, clear of the cards on both sides by half its width
(the same `barStop` that places the bar of a connection), and it takes the pointer, so it can be pressed and hovered like the line. Where no free stretch is long enough (two cards close together) the label sits in the middle of the longest and, because it
would reach over a card, takes no pointer: a press meant for a card reaches the card; the line itself can still be pressed on the free stretch. The SVG group of a line has the class `ge-mapline` (it was `ge-mapping`, which is also the class of the rows of a placed action's window and
brought a `display: flex` to the group).

**One model reads the places.** `referencesOf` gives the start of every reference in its text (`index`, from the same match that finds it, so `text.slice(index, index + shown.length)` is the reference: a property that the test holds for every case of the grammar
fixture, alone, twice in a text and in a setting). `occurrencesOf(nodes)` lists every reference that makes a line with the node that reads it, the setting (`key`), the way to the text inside the value (`path`: `[]` for a text, else the indexes and keys of a list or an object) and
the span; `mappingOf` is built on it and its lines carry their `occurrences`, so there is one reading and no second one. Keys of a node's settings that start with an underscore are no settings (the draft's mock and test cases and the placement number are kept under such keys; the
engine renders none of it): the line model skips them. The settings the editor loads do not hold them today, so this is a guard that costs nothing and keeps the model right if one ever did.

## 3. Consequences

- The sentence of ADR-152 "every card stays fully usable in both tabs" holds for the cards, not for the pins and the connections of the flow.
- Texts exist in English and German (`editor.mapping_lines.*`); nothing of the view is stored in the browser.
- The explorer, the text mapping, the suggestions and the Definition view are unchanged.
- The panel and the line hold what a later step needs to change a reference (the occurrence has its setting, path and span), but nothing here writes.
- A label that does not fit between two cards is drawn over their edges; the cure is more space between the cards, not a router.
- Not built: drawing a line, changing, moving or removing a reference, a history, the states of a broken or unfitting mapping, adding nodes in the Mapping view, an HTML tooltip in place of the native one.

## Update (2026-12-08): the details can remove a reference

[ADR-159](159-a-mapping-is-removed-in-the-mapping-tab-and-the-change-can-be-undone.md) changes two sentences of the decision above: the details are no longer read only (each row has a Remove button that takes that one reference out of its setting), and the list under "Not built" shrinks by removing a reference and by a history of mapping changes.
