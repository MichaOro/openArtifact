# ADR-181: The lines of the Mapping tab run round the cards, and the line pointed at stands out

**Status:** Accepted (the owner decided the six questions of the concept on 2026-12-12; stages 1 and 2 of three are built, stage 3 is not; stage 2 is addendum 1, the distance of the detours addendum 2)  
**Date:** 2026-12-12  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-152](152-the-mapping-tab-shows-the-references-as-lines.md) (a line is no longer one curve between the nearest sides of two cards: it has a place of its own on a side, goes round the cards in a free channel where the curve would run through one, and its label is placed by a rule), [ADR-158](158-in-the-mapping-tab-the-flow-is-inert-and-a-line-can-be-read.md) (the lines run behind the cards only as the last way, marked `is-fallback`; a label beside its line takes the pointer), [ADR-169](169-the-mapping-tab-in-the-pipeline-editor.md) (a line over a stage keeps out of the name and the "+" in its header)  
**Amended by:** —  
**Relates to:** [ADR-177](177-inputs-of-a-guard-action-are-mapped-where-the-guard-is-attached.md) (closes 8.12, "setting apart two lines of the Mapping tab that run on top of each other"; the line of a guard's place has the shield in its label), ADR-153 and ADR-165 (the connections of the flow, Definition, are not touched)  
**Implemented in:** `openartifact/static/js/editor/mapping-routes-model.js` (new: `routeMapping`, `routesOf`, `channelCandidates`, `sidesOf`, `ROUTE`, `MAPPING_LANE`), `geometry.js` (`mappingCurve`, `polyline`), `edge-pill.js` (`pillAt`, `GLYPH_WIDTH`), `canvas.js` (`#drawMapping`, `#routeMapping`, `#stateOf`, `#lineAt`, `#pointLine`, `#focusMapLine`, `#paintActive`), `static/css/editor.css`, `static/css/tokens.css` (`--mapping-dim-opacity`, `--mapping-dim-opacity-broken`); `tests/js/mapping-routes-model.test.mjs`, `tests/e2e/test_mapping_line_routes.py`; stage 2 (addendum 1): `editor/mapping-focus-model.js`, `editor/mapping-counts.js`, `editor/mapping-details.js` (`MappingDetails` shows a card), `canvas.js` (`#focusedCard`, `#paintActive`, `#placeDetails`), `static/css/editor.css`; `tests/js/mapping-focus-model.test.mjs`, `tests/e2e/test_mapping_card_focus.py`. No migration  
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
- The picture does not depend on the order the lines come in, nor on any id: the same graph gives the same picture in every load, copy and import (the ids of the nodes and so of the lines are new in each of them). A redraw while a card is dragged stays cheap.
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
- **Lanes.** The runs in one channel are put in lanes 12 units apart (left-edge, greedy, along the channel) and two runs in one lane keep 14 units from each other. Rounds repeat while a line fails (at most 6): a line that fails takes its next way, the others keep their paths. Where the first lane lies, and where a stack of lanes starts, is addendum 2.
- **Ties (the same picture in every load).** Wherever two lines are equal in a rule (their places on a side, which of two stubs is made longer, the lane of two runs that cover the same stretch, the order the labels are placed in) the tie is broken by what stays the same when the graph is loaded again, never by an id and never by the order the lines come in: first by a rule of geometry where the rule has one (the nearer card first on a side; the line whose ends lie higher in the higher lane, so a run that comes down at both ends stays above one that goes on down), then by the **rank** of the line, which is the order of the places of its two cards (top to bottom, left to right, the first card before the second), then the `key` the canvas gives it (the names of the two cards and the segments of its references), and only for two lines that are the same in all of that, the id (their pictures are then the same). The obstacles are put in the order of their places too. The test routes one scene with the ids renamed and the lines shuffled and asks for the same routes per line.
- **A run keeps off the free lines.** A line that is free is drawn before the lanes are given; a run that would then keep company with one (more than 12 units of it nearer than 5.5 to the other and in nearly the same direction: the end of a curve that comes into a card beside the channel does) is moved, 2 units at a time and at most a lane, to the nearest place that is quiet, as far from the other runs of its channel as a lane is. The rule "no two lines run side by side for more than 24 units" of the browser test holds in the example graph for every order of the ties, and does not stand on a lucky order.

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

## Addendum 1: selecting a card (card #650, 2026-12-12)

**Context.** Stage 2 of the three the owner commissioned. A graph of many lines is still a picture one has to follow with the eye; the concept's option C in its light form (the lines stay) says what helps: select a card and see
its lines, see on every card how many lines come to it and leave it, and read the same as a list. The owner took the concept's recommendations. The routes, the places, the lanes and the labels of stage 1 are not touched; a label
that lists several references of one pair ("x, y, +2") stays as it is.

**Selecting a card.** A card that is selected on its own (a click, a tap, or Space on a focused card; Enter still opens its settings) and is on at least one line keeps **its lines** full: the lines that start or end at it are
`is-active` as the line pointed at is in 3.5 (thicker, the heavier frame on the label), the others step back to `--mapping-dim-opacity` (a broken or warning line to `--mapping-dim-opacity-broken`), the cards at the **other ends** of
its lines have the frame `is-line-end` (the selected card has its own selected look and is not framed), and the layer says `has-card-focus`. A card on no line, and a frame of several cards selected together, change nothing.
**Pointing at a single line wins** for the moment (the mouse over it or over its row, the keyboard on it): that line alone is active and its two cards are framed, and when the pointer or the keys leave it the card's lines are the
active ones again. Escape, a press or tap on the empty canvas, and the close button of the details let go of the card: the rest state is the picture of stage 1. All of this changes classes only: no line is routed or drawn again
for a selection.

**More than eight lines: stubs.** In a graph of more than eight lines (`STUB_THRESHOLD`) the lines that are not the selected card's are **reduced to stubs** while a card is selected: only the first and the last 34 units of each
(`STUB_LENGTH`; the concept's 34) are shown, in the dimmed opacity, with the arrow and the start dot, and their labels are not shown; the middle of such a line neither takes the pointer nor is drawn, so that the picture of a
dense graph is the card's lines and the places the others start and end at. The rest state shows all lines in full, as before (the owner kept the lines: the concept's stubs for a graph with no selection are not built). A line
pointed at is whole again for as long as it is pointed at, and the others keep their stubs, so the picture does not change shape under the pointer. A line that is broken or does not fit is never reduced (nothing wrong may
vanish), and a line too short to have anything left out (80 units) is only dimmed. The stubs are cut from the points the router already gives (`route.points`, a point every 2 units), so no line is worked out again; in a graph of
eight lines or fewer none is made. *What was left to decide:* a stronger dimming only would have kept the whole of every line in the picture; stubs read better in the example graph (ten lines, four of them the card's), and the
eight is the concept's number, a decision and no measure.

**Counters.** Every card in the Mapping tab carries two counters in its lower right corner: "← n" for the lines that come to it and "n →" for those that leave it, with the name in words ("Gets values from 2 nodes", "Gives values
to 3 nodes", plural forms in `en.json` and `de.json`). They are ONE flexible icon list (`MAPPING_COUNTS`, a variant of `components/icon-list.js`, `editor/mapping-counts.js`): fixed order (gets, then gives), only what is active, no
gap, anchored at the right edge and growing to the left; a card on no line has no list. The corner is the one place of a card that no other mark uses (the badge of the broken references is at the top left, the anchor on the top
edge, the icon list of the shield and the mock pin at the top right); the counters are smaller than the room the card keeps at its right for the labels of its ports, so they do not cover its name or its caption (the e2e test
measures it), and a stage keeps them clear of its resize grip. The colours are tokens (`--color-accent`, `--color-surface`, `--color-text-primary`), so both themes follow. *What was left to decide:* the number is the number of
**lines**, so of the other cards the data comes from and goes to, as in the concept's mock: two references of one pair are one line and one counted card, and the row of the list says which values. The nodes of an action or a
pipeline count alike, and so does a stage (a guard on it reads a value).

**The details of a card.** The details panel of 3.5 shows a selected card, beside it where that covers no other card (to its right, to its left, under it or over it, 12 pixels from it), else at the place of the view where it covers the least of them, a card at the other end of one of its lines counting four times as much as another, a sample of one of its own lines (one in about 16 units of the route) counting as a small piece of a card, and the nearest place winning a tie (`detailsSpotOf`, pure; it follows the card and the zoom): the name of the card as its title and
two lists, **Gets values from n nodes** and **Gives values to n nodes**, a direction with no line is not there. A row is one line: the other card, what is on the line (its label, "x, y, +2" for several), where the references sit
(the settings of the node that reads them, named as the details of a line name them, and the place of a guard with the shield), and, for a line that does not fit or warns, the sign and the word of its details. The rows of a group
are in the order of the names of the other cards. A row is a button with the name of its line as its accessible name (the line's own): the pointer or the keys on it point at its line, and pressing it selects that line (Enter,
Space, a click, a tap: the same as pressing the line; the card lets go and the line's own details follow). Space on a card also moves the keys to the first row, and Escape in the list lets go of the card and gives the keys back
to it. The broken references of a node (its badge) are still shown in the same panel in place of the lists, and the lists come back when they are closed. A card with no line has no panel. The list is **put away** (the lines stay emphasised) while the card's own window is open and when a drag from an anchor begins, because it stands beside the card, over its neighbours, which are what both are about (`Canvas.dismissCardList`); pressing the card again, or any other pick, brings it back. It is the same component
(`MappingDetails`), its content sized and scrolling when it is long; no window of a new kind.

**The keyboard and the screen reader.** The groups of the lines are in the order of the page, which the Tab key follows, and it was the order the settings were read in. It is now the order of where the lines are: **card by card**
(a row of cards from the left, the rows from the top down, cards whose tops lie within 40 units are one row), the lines of a card together, and within a card by where each starts. A line the router left out comes last. The
selected card says its counts in words in its description ("mapped with: A, B. Gets values from 2 nodes. Gives values to 3 nodes") and in one polite notice when it is picked; the other cards keep the description of stage 1.

**Left alone.** `routeMapping`, `routesOf` and `channelCandidates` (stage 3 replaces the channel step and leaves all of this as it is), the label "x, y, +2", the move arrows of the cards, every control of the Mapping tab, the picker
and its keys (M), the badge, the guards' shield, and everything of the Definition tab.

**What stage 3 must know.** The stubs and the order of the lines read `route.points` (the path of every line as points, every 2 units, from the start to the end of the line, also for a fallback) and `route.start`; a router on a
grid must keep giving both (the placement of the details of a card reads `route.points` too, to keep clear of the card's own lines). Nothing else of the routes is read by this stage. The geometry assertions of `test_mapping_line_routes.py` are run again with a card selected (`test_mapping_card_focus.py`).

**Tests.** `tests/js/mapping-focus-model.test.mjs` (the counts, the lines of a card, the two lists with a guard's place, a line that does not fit and two references of one pair, the order of the lines, the stubs and the rule of
eight); `tests/e2e/test_mapping_card_focus.py` (counters in the action editor and in the pipeline editor, the lines that are active, framed and reduced, a line pointed at while a card is selected, Escape and the empty canvas, a
tap, the two lists and their rows, a row pointed at and pressed, the keyboard, the words of the screen reader, the order of the lines, the geometry while a card is selected and moved, the German texts, both themes).

## Addendum 2: a detour hugs what it goes round (owner's feedback on the distances, 2026-12-13)

**Context.** The owner saw stage 1 and found that in places the lines keep a very wide distance from the cards, which is not necessary; the distance of the first line from the Code node in his second picture is the one to take. Two
causes: (1) the way round the whole graph was measured from the **bounding box of everything** (all cards, the frames, the greyed Trigger and Output, the tool cards that stand on no line), so one line that had to go round got the lane at
the far edge of the graph; (2) the lanes of a gap lay **in the middle** of it, so in a wide gap they hung far from both rows. The channels were also tried in the order of their kind (a gap, then the whole graph), not by what the line
costs.

**The rule.** A detour **hugs what it goes round**.

- **The first lane** of a way lies `FIRST_LANE` = 24 units from the edge of the cards it passes (the clearance of 6 and 18 more); the further lanes stack **away from the cards**, `LANE_STEP` = 12 apart, with no empty lane between two
  used ones. The long run of a stack is compact; the spacing of the lanes is not made smaller (12 units, far above the 5 units of the rule "no two lines run side by side" of ADR-181 3.3).
- **Only the obstacles between the two ends count.** `channelCandidates` offers, for a line, the gaps between the rows its run meets (`hugs: true`), the ways **just outside the cards its run meets** (above and below the row, left and
  right of the column; `outer: "low" | "high"`; the key says where) and, **last**, the way round the whole graph, which is now the fallback when the others are blocked. A card far away, a frame, the greyed Trigger and Output and a
  tool card no longer move any lane. A stage frame is no obstacle for a line that starts or ends in it (the header's title and the "+" stay), so between two stages of different height past a router the run lies the clearance
  under the router, not under the taller frame.
- **The shorter way wins.** The candidates are sorted by what the line strays (the distance of the lane from its two ends, plus a penalty for a way whose first piece is blocked), then by the coordinate of the lane; at most five near
  ways are tried, then the whole graph. No tie is broken by an id (3.3, "Ties").
- **Where a stack starts.** A way outside the cards starts at its anchor and goes away from the cards. A gap with lines from **both** sides and room for both has **two stacks**: the lines from the low side start at the
  clearance from the row above and go down, those from the high side at the clearance from the row below and go up, and the middle of the gap stays empty. A narrow gap that has no room for that keeps one stack on the side with less
  travel, the room shared out when the lanes need all of it. The lanes of lines whose first lane lies in one place (one axis, one direction, one coordinate) are **one stack** and share its lanes even if their channels have different
  keys, so two lines that go round one row do not lie on top of each other because their channels were found apart.
- **Stacks that meet** (a gap's stack and the way outside it, or two ways outside whose obstacles differ by a few units) keep a lane apart: from the cards outward the runs are put in order of where they lie and each one that is
  nearer than a lane to a run it shares a stretch with is moved on (`spaceRuns`). The nudge of 3.3 ("A run keeps off the free lines") works on every detour now, not only on the outer channels.
- `route.points` and `route.start` are unchanged; `route.channel` is the coordinate of the first lane of the line's stack.

**Compact or no long parallel run?** The two pull against each other: the nearer the lanes lie to the cards, the more of them lie side by side over a long stretch. The rule chosen: the lanes are a lane (12 units) apart, as in stage 1
(more than twice the 5 units of the browser test), and what changes is where the stack **starts**, not how close its lanes lie. A row of ten cards with fourteen references is drawn in two stacks of six and two lanes that hug it, the
first one 24 units from the row, instead of one stack that started 120 units under it.

**Measured** (the model, canvas units). The two pictures of the owner as scenes: the `mode` line between two stages of different height lay 180 units under the router and now lies 24 (the browser test asserts at most 30); the long
row, whose lane stack started 120 units under the row, starts 24 under it and the outer lane lies 84 under the row instead of 180. Over 250 random rows of cards, the pairs of horizontal runs nearer than a lane fell from 391 to 47, and
the total length of the lines from 1,590,783 to 1,518,084 units. The router costs the same: median 18.4 ms before and 18.7 ms after (p95 21.5 and 21.6 ms) for 94 redraws of 32 cards and 40 lines while one card is dragged (a
denser random graph than the one of 3.6).

**Tests.** The model tests pin the first lane at the clearance from the cards it passes, the outer way that follows the cards between the two ends and not the bounding box (a far card and a frame change nothing), the shorter way past
a router between two stages, a wide gap with two stacks and an empty middle, a narrow gap kept in the middle, and the spacing across stacks. The browser test builds both of the owner's pictures (`_two_stages`, `_long_row`) and asserts
that no lane lies further from the edge of the cards it hugs than the first lane's distance plus a lane for each other lane of its stack and a little (`_assert_hugs`; it also runs in the example graph at rest, after a move and zoomed).
Two tests of stage 1 encoded the way that addendum 2 replaces and are rewritten with the same intent: the pair test (two lines that run in opposite directions between the same two cards: they now pick the shorter way each, and
every pair of runs still keeps a lane apart) and the header test (the run that crosses a stage lies under the stage's header band at the first lane and not under the frame).

**For stage 3 (the grid router in place of the channel step, `options.candidates`).** Whatever replaces `channelCandidates` must keep these, or the distances come back: (1) a channel is `{key, axis, anchor, outer, lo, hi, cost}`;
`anchor` is the coordinate of the **first** lane, **at `FIRST_LANE` from the cards**, not in the middle of a gap; (2) set `hugs: true` only for a gap between two rows; without it the lanes are laid in a row round the anchor, as in
stage 1; `outer: "low" | "high"` says that lanes stack away from the cards on that side; (3) offer the candidates **sorted by cost** (the stray) with a tie by the anchor, the cheapest first; no order by kind and no tie by an id or by the
order the lines are given in; (4) measure ways from the **cards between the two ends** (the blocked stretches of `blockedAcross`), never from the bounds of the scene; (5) keep `route.points` (a point every 2 units) and
`route.start`; the nudge and `spaceRuns` act on `run`, so a path a grid router draws itself must come back through `run` and `way` or take the same care (no run closer than 5.5 units alongside another for more than 12). The order of
the ties is `rank` (the places of the two cards), then `key`, then the id only for lines that are the same in all of it.

**Not built, for stage 3.** At a crossing in a narrow gap the corner of a detour can cover the middle of a short free line: in the browser test of the branches (an If between two actions of a stage, a line to
the next action 45 units long, and a detour from the same side of the If that now runs under the row because that is the shorter way) the detour's corner lies over the middle 18 of the 45 units, and the line takes the pointer only
near its two ends. The line is still pressable, and the ladder has no rule that looks at it. A rule for it belongs to the grid router: a cost for a way that covers more than a share of the length of a free line, or the shorter
line taking the pointer at a crossing. The browser helper that looks for a point that takes the pointer (`_free_point`) now looks near the ends of a short line too.

**Left alone.** The places on a side, the stubs, the labels, the ladder (curve, detour, fallback), the selection of addendum 1, and everything of the Definition tab. This addendum changes `channelCandidates` and the lane step
of the model that addendum 1 called "left alone" for stage 2: stage 2 touched neither.
