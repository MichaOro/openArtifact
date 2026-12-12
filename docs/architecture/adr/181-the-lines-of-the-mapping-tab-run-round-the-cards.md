# ADR-181: The lines of the Mapping tab run round the cards, and the line pointed at stands out

**Status:** Accepted (the owner decided the six questions of the concept on 2026-12-12; stage 1 of three is built, stages 2 and 3 are not)  
**Date:** 2026-12-12  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-152](152-the-mapping-tab-shows-the-references-as-lines.md) (a line is no longer one curve between the nearest sides of two cards: it has a place of its own on a side, goes round the cards in a free channel where the curve would run through one, and its label is placed by a rule), [ADR-158](158-in-the-mapping-tab-the-flow-is-inert-and-a-line-can-be-read.md) (the lines run behind the cards only as the last way, marked `is-fallback`; a label beside its line takes the pointer), [ADR-169](169-the-mapping-tab-in-the-pipeline-editor.md) (a line over a stage keeps out of the name and the "+" in its header)  
**Amended by:** —  
**Relates to:** [ADR-177](177-inputs-of-a-guard-action-are-mapped-where-the-guard-is-attached.md) (closes 8.12, "setting apart two lines of the Mapping tab that run on top of each other"; the line of a guard's place has the shield in its label), ADR-153 and ADR-165 (the connections of the flow, Definition, are not touched)  
**Implemented in:** `openartifact/static/js/editor/mapping-routes-model.js` (new: `routeMapping`, `routesOf`, `channelCandidates`, `sidesOf`, `ROUTE`, `MAPPING_LANE`), `geometry.js` (`mappingCurve`, `polyline`), `edge-pill.js` (`pillAt`, `GLYPH_WIDTH`), `canvas.js` (`#drawMapping`, `#routeMapping`, `#stateOf`, `#lineAt`, `#pointLine`, `#focusMapLine`, `#paintActive`), `static/css/editor.css`, `static/css/tokens.css` (`--mapping-dim-opacity`, `--mapping-dim-opacity-broken`); `tests/js/mapping-routes-model.test.mjs`, `tests/e2e/test_mapping_line_routes.py`. No migration  
**Affected chapters:** [UI catalog](../../guides/ui-catalog.md), the handbook page `graph-editor-mapping`

Builds on [ADR-152](152-the-mapping-tab-shows-the-references-as-lines.md) (the lines), [ADR-158](158-in-the-mapping-tab-the-flow-is-inert-and-a-line-can-be-read.md) (the lines run behind the cards and can be selected) and [ADR-177](177-inputs-of-a-guard-action-are-mapped-where-the-guard-is-attached.md) (which left the lines that lie on top of each other as 8.12). The concept is outside this record; the six questions it left open were answered by the owner on 2026-12-12, and 3.2 to 3.6 say how.

## 1. Context

A line of the Mapping tab was one curve (`mappingPath`) from the side of the first card that faces the second to the side of the second that faces the first. That has four faults that show as soon as a graph has more than a row of cards:

- A curve between two cards that are not neighbours runs through the cards between them. ADR-158 clipped it there, so the line is drawn only where no card is: a long line is a few dotted pieces in the gaps, and where it comes out is a guess.
- Two lines that end on one side, or leave it, meet in one point; a pair in both directions lies on top of each other (the offset of 12 units of `mappingPath` separates only that pair).
- The labels sit on the middle of the line, so they pile up where lines meet.
- Nothing says which line one looks at: in a graph of 30 lines the eye has to follow one dotted curve through the others.

ADR-177 8.12 named the second fault and left it. The owner has read the concept (option A, the defensive one) and commissioned three stages: the routes and the pointing (this record), the selection of a card, and a router on a grid. Stages 2 and 3 build on the module of this stage.

## 2. Decision drivers

- A line never gets worse than before: where no better way exists, the old picture is drawn, not an error.
- One model for the action editor and the pipeline editor (one `canvas.js`), no new dependency, plain ES modules, no build step.
- The geometry is pure and testable without a browser, and the browser test measures what is on the screen.
- The picture does not depend on the order the lines come in, and a redraw while a card is dragged stays cheap.
- Nothing is told by colour or dimming alone.

## 3. Decision

### 3.1 A pure model, and a canvas that draws what it says

`editor/mapping-routes-model.js` takes the lines (a pair of cards each, with the width of the label), the rectangles of the cards and the frames of the stages, and returns for every line: the path `d`, its `points` (every 2 units), `start` and `end`, `mode` (`free`, `detour` or `fallback`), the `channel`, `lane` and `run` of a detour, the `slots` it holds on both sides, and the place of its `label` (`x`, `y`, `width`, `height`, `beside`, `overCard`). `canvas.js` `#drawMapping` draws the path and puts the label there; nothing of this is stored. The lines are sorted by their id first, so the same graph gives the same picture. A card with no size, a missing card and a line from a card to itself are left out, and the canvas draws such a line with the old `mappingPath` (the safety net, also for an exception of the model, which is caught).

The interface a later step plugs into is `routeMapping(lines, boxes, { frames, candidates })` and `routesOf(routes, cardId)`.

### 3.2 The ladder of a line

Every way is tried before it is taken: its points are tested against the cards that are not the line's own (a clearance of 6 units), against its own two cards (the path may touch them at its ends only) and against the name and the "+" of a stage's header (a stage is no card: a line may run over its frame). Per line, in this order:

1. **Free.** The curve of `mappingPath` (now `mappingCurve`, which gives the same string), with the places of 3.3 as its ends. The owner's decision: the curved style stays where a line is free.
2. **Detour.** A straight piece out of the card, across into a free channel, along it, across to the other card and a straight piece in, with rounded corners (the radius `CORNER` of the connections of the flow). The channels are the gaps between two rows (or columns) of cards that are at least 12 units wide after the clearance, cheapest first (at most 5), then the two ways round the whole graph at 24 units from the outermost card or frame. The ends are not moved by this: a detour leaves the side the curve would have left.
3. **Fallback.** The curve again, marked `is-fallback` on the line's group (and `data-mapping-route="fallback"`): the canvas draws it as ADR-158 describes, clipped behind the cards, and it stays selectable and readable. The owner's decision.

### 3.3 Places, stubs and lanes

- **Places on a side.** Every end of a line on a side is a member of that side; they are ordered by where each goes (a pair in both directions keeps the role `mappingPath` gave it) and spread 14 units apart round the middle, 16 units from the corners. A side with one line keeps the shift of 12 units of `mappingPath`, so a free pair is drawn exactly as before.
- **Stubs.** A detour leaves a side with a straight piece of 16 units; each further detour that leaves the same side the same way has one 10 units longer (nesting by rank, so detours do not cross at their corners), and two straight pieces into a channel that share a stretch nearer than 8 units are moved apart.
- **Lanes.** The runs in one channel are put in lanes 12 units apart (left-edge, greedy, along the channel) and two runs in one lane keep 14 units from each other. Rounds repeat while a line fails (at most 6): a line that fails takes its next way, the others keep their paths.

### 3.4 Labels

The labels are placed after all the lines, in four steps: on the line, clear of every card, of the other labels and of the other lines; else on the line over the edge of a card (the owner's decision: **in the narrow gap of the default layout a label may overhang a card; the default gap is not changed**); else beside the line, on the side with less overlap; else where the line is. A label that overhangs a card has the class `is-over-card` and takes no pointer, so the card keeps it. The width is that of the pill; for a line that leads into the place of a guard (ADR-177) it is wider by the shield (`GLYPH_WIDTH`, 16 units) and the label carries the shield icon, in the colour `--layout-accent` of the shield on the cards. A line with several references keeps the label "x, y, +2" (stage 2 may change it; the owner's decision).

### 3.5 Pointing at a line

The line the mouse is over, else the one the keyboard is on (`:focus-visible` only), else the selected one, is **active** (`#paintActive`; only classes change, no line is drawn again for it):

- the other lines step back to the opacity `--mapping-dim-opacity` (0.3), a line that is broken or warns only to `--mapping-dim-opacity-broken` (0.5), so "something is wrong" does not vanish;
- the two cards it joins have a frame (`is-line-end`, 2 px in `--color-accent`, 3 px off the card);
- the line is thicker and its label has the heavier frame, so the dimming is not the only sign;
- every line has a **start dot** at the card its data comes from (always, not only for the active line, so a direction is told at rest too; red for an unfit line).

A mouse that leaves lets go after 80 ms, so crossing the gap between a line and its label does not flicker. A touch screen has no "over": the tap that selects a line does the same. A stale id (a redraw took the line away) points at nothing. A label that sits beside its line takes the pointer on its own (the hit stroke of the line, 24 units wide, does not reach it); a label on its line is reached through the hit stroke as before, and where the hit stroke of one line lies over the label of a neighbour that runs a lane beside it, a pointer on the label belongs to the label's line (`#lineAt`). A label that overhangs a card takes none.

### 3.6 What it costs

Measured in the browser (Chrome, an action editor with 32 cards and 40 lines, 94 redraws while one card is dragged, 10 switches to the tab, two runs each): the redraw of the mapping takes a median of 60.6 ms before this change (p95 66 ms) and 10.0 to 10.7 ms after (p95 20 ms); switching to the tab takes 30.2 ms before and 4.6 to 5.7 ms after. The new drawing is not slower: the old one found the free stretch of every label by asking the path in the page for a point at each step (`barStop`, `getPointAtLength`), the new one reads the place from the model, and the model keeps a path whose shape did not change between two rounds and tests every other point of a path. No cheap path while dragging is needed; if a graph ever needs one, `options.candidates` is the place.

## 4. Considered options

- **A, defensive (chosen):** keep the curve where it is free, a detour where it is not, the old picture as the last way. No line is worse than before; a graph can be left as it is.
- **B, a router on a grid for every line:** one rule for all, but every line changes shape and the curved style goes. It is stage 3, as a replacement of the channel step only.

## 5. Consequences

**Built.** The lines go round the cards and have places, lanes and labels of their own; the line pointed at stands out; the shield and the start dot; the document of the tab (UI catalog, handbook page) says so.

**Where a line is still a fallback.** (1) A graph packed so closely that the way out of a card is shut on both sides it could leave by: the e2e test builds one (a card right above and another right below the way out, and a third between the card and its target). (2) Many detours that leave one side of one card: they nest, each one 10 units further out than the one before (the first piece of 16), so about the fifth detour out of one side in a gap of 50 units (the gap of the default layout) needs more room than there is, and the line takes its next way and, if there is none, the old picture. (3) Cards that lie on one another: no channel exists between them. In the measurement graph (30 cards on a grid, 40 lines, one card of it lying across two others) 3 of the 40 lines are fallbacks, one of the second kind and two of the third; in the example graphs of the tests (the eight cards of the concept, one stage, ten lines) none is, and in every other test graph none is. More rounds do not help: the ways of such a line are all shut. A fallback is today's picture.

**Accepted.** Lines that cross are drawn crossing (the owner's decision, no bridges, no hops). A detour may run over a stage frame and across the empty body of a stage. Labels of lines in the narrow default gap may overhang a card edge.

**Not built, by decision.** The selection of a card that highlights its lines (stage 2; `routesOf(routes, cardId)` is the entry), a router on a grid in place of the channel detours (stage 3; the step is `channelCandidates`, `options.candidates` replaces it and leaves the places, the checks, the lanes and the labels), a label that keeps its size at any zoom, a change to the default gap of the cards, and anything in Definition (its connections and `test_edges_under_cards.py` are the counter-check).

**Documents.** The paragraph of the Mapping tab in the UI catalog, the section "What you see" of the handbook page, the relation lines on ADR-152, ADR-158, ADR-169 and the note on ADR-177.

## 6. Tests

`tests/js/mapping-routes-model.test.mjs` (the model without a browser: a free pair equals `mappingPath`, all four directions, no point of a detour in a foreign card, channel between the rows against round the graph, places 14 units apart, the pair in both directions, lanes, the fallback, degenerate cards, the header of a stage, determinism, the labels, `candidates`, `routesOf`); `tests/e2e/test_mapping_line_routes.py` (the lines sampled in screen coordinates: none in a card that is not its own, no two ends in one point, no two labels over each other, none beside another for a stretch, after a move, at zoom one half and after a change of tab; a graph with no way round has `is-fallback` and the line is selectable; the dimming, the frame, the keyboard, the tap on a touch screen, the dot, the shield and the colours in both themes).
