# ADR-095: The board has a Grouped view: a card with a parent is a row under its parent

**Status:** Accepted  
**Date:** 2026-11-28  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-011](011-board-interactions-sse-and-pointer-dnd.md) (the cards of a lane can be drawn under another card), [ADR-091](091-board-search.md) (the search finds a card that is a row)  
**Implemented in:** `static/js/tasks/grouping-model.js` (the rules, pure), `static/js/tasks/children-overlay.js` (the window with all the children, add.4), `static/js/components/long-row.js` (the long row, add.2), `static/js/components/header-tools.js` (the header of a dialog, add.2), `static/js/components/form-plan.js` and `form-view.js` (`enabled_when`), `static/js/tasks/board.js` (`setView`, the accordions, the counts), `static/js/tasks/main.js`, `templates/index.html`, `static/css/components.css`, `ui/forms/personal.yaml` and `api/settings.py` (the setting `board_view`), `tests/js/grouping-model.test.mjs`, `tests/e2e/test_grouped_view.py`, `tests/e2e/test_grouped_overlay.py`  
**Affected chapters:** guides [UI catalog](../../guides/ui-catalog.md), [API reference](../../guides/api-reference.md)

## 1. Context

A card has at most one parent and any number of children (a tree). With an epic, its work packages and their tasks the board shows every card
in its lane, and a card with many children is one card among dozens. The owner wanted a second way to look at the same cards, chosen by each user.

## 2. Decision

- **A personal setting *Board view***: `classic` (the default, every card in its lane) or `grouped`. It is stored with the other personal settings (`personal.board_view`, no migration), saved when it is changed, and the board follows it **live** (`settings.changed`), also in other tabs.
- **Presentation only.** Nothing about a card changes: its lane, status, position and parent stay as they are; a card is moved to another lane only in its own dialog, and a parent never moves its children. Back in the classic view every card stands in its own lane.
- **Which cards leave their lane.** A card that has a parent **on the board** and **no children of its own** is not drawn in its lane; it is a row in the accordion of its parent. A parent that is archived or deleted is not on the board: its children are cards of their lanes again.
- **A card with children is an accordion.** Below its text a button (a chevron and the number of children) opens a list of its **direct** children, one row each: `#number title` on one line cut with `…`, the lane of the child itself as a chip, and the state of its run when it has one. A row opens the card like a click on the card; rows cannot be dragged. The list has a fixed height and scrolls itself. Open or closed is kept per card in the browser (`oa-board-groups`), closed by default.
- **Depth without nesting.** An accordion holds one level. A card that is a child **and** has children (a work package under an epic) is both: a row under its parent and a card of its own in its lane with its own accordion. The depth of the tree is the depth of cards on the board, not of accordions in accordions.
- **Counts.** A lane's badge counts the cards the lane draws; its title says how many more are in the accordions of their parents.
- **Search.** A card that matches its query and is a row is found through its parent: the parent is shown, its accordion opens by itself and holds the rows that match. A card is never shown in its lane by the search while it is a row.
- **The line of a card** reads `Parent: #15 Title` (the number before the title, here and in the card dialog). The count of sub-artifacts is written only in the classic view; in the grouped view the accordion says it.

## 3. Consequences

- A card is drawn twice only when it is both child and parent (as a row and as a card), by design.
- A child in the accordion of a parent in another lane stands visually in a lane it is not in; the chip on the row names its real lane.
- The classic view is the default; the grouped view has no effect on the API, the MCP tools, the rules of the lanes or the runs.

## Addition 1 (2026-11-28): archived children, the list window, the way back, and the setting Accordions

The board loads only cards that are not archived, so an archived child was invisible: nothing on its parent said that there was one. The owner decided:

- **The server counts them.** Every card read carries `archived_children` (an integer, **direct** children only; an archived card keeps its parent link, ADR-071). It is derived on every read (`GET /api/tasks`, one card, and the card of every event after a save), never stored. `GET /api/tasks` and `GET /api/v1/artifacts` take `parent` (an id or a number, `#` allowed): only the direct children of that card; with `archived=only` that is the list of its archived children (newest archived first); `X-Total-Count` counts the filtered list. A `parent` that names no card matches no card.
- **The last row of an accordion is "+N archived".** It is a row of the same style (a dashed outline, muted), shown as soon as one direct child is archived, and always last. A card whose children are **all** archived still has an accordion; it holds this one row and its header counts the visible children (0). A child that has archived children of its own stays on the board (its accordion is where they are reached), like a child with live children. While a search is on the row is not drawn (a search looks at the board only).
- **The list window.** The row opens a window (`#children-overlay-modal`, `tasks/children-overlay.js` since add.4, which also shows the children on the board) with a row per archived child: `#number title` on one line cut with `…`, the lane it was archived from and the day. It keeps itself current while open (a card archived or restored changes it). A click on a row hands the card to the page: the archive view replaces the lanes and the card is open in its read-only window.
- **Back to board.** That window gets a button *Back to board* before its close button (`data-modal-origin`, set with `ArtifactDialog.setOrigin`, dropped when the window closes or another card is opened, so the normal ways into the archive show none). It returns to the board; the list window stays **closed** (my call: the owner did not say whether the list should come back). *Close* leaves the user in the archive to pick another card.
- **Live.** Archiving and restoring publish `board.resync` after `task.updated` (as before), and the board reloads on it, so the count and the row follow at once without a new event; a deleted archived card (the rules of ADR-071) also reloads the board. No event was added or changed.
- **The classic view** writes `N sub-artifacts · M archived` in the line of a card (M is **not** part of N) and M is a link to the same window. The grouped view has it as the row instead.
- **The setting *Accordions*** (`board_groups_open`: `closed` default or `open`, directly under *Board view* in the personal settings, German *Akkordeons: offen / geschlossen*) is the state of an accordion the user has not touched. It is greyed unless the Board view is Grouped, with the reason under it: this is the form manifest's new `enabled_when` (same shape as `visible_when`, with `disabled_help` for the reason; the field stays drawn). What the user opened or closed by hand is kept per card in the browser (`oa-board-groups`, now `{id: open}`; the first version's list of open ids still reads as open); **changing the setting forgets those choices** so it takes effect at once, in this tab and, through `settings.changed`, in the others.

## Addition 2 (2026-11-28): one long row for every list, and the header of the dialog as a flexible icon list

The owner looked at the first version and decided two things about the look, both for reuse and not for another special case:

- **The header of the card dialog is a flexible icon list** (`components/header-tools.js`, the variant `HEADER_TOOLS` of `icon-list.js`, the same rule as the status bar and the card icons: fixed order, only the active entries, no gap, anchored at the right edge). The places, left to right: the artifact number (10), *Back to board* (20, only when the card was asked for from the board), the close button (30). Without the way back the number stands directly beside the close button; with it the number stands beside the way back. The number is no longer in the middle of the header: the macro `modal` puts number, origin button and close button in one `.modal__tools` element when a dialog has `subtitle` or `origin`; `ArtifactDialog` switches the entries with `tools.set(key, visible)`. The number keeps its copy/reference title.
- **The long row** (`components/long-row.js`) is the row of the archive page (ADR-069 addendum 13) made available to every list: two lines in a grid, the title at the left and the number at the right on the first line, the lane (a dot in its hue and its name) at the left and a note (the day of archiving, the state of a run) at the right under them. It is built from `cardBody` of the management pages, so the archive page and the new users share both the markup and the CSS rules (`management.css`: the rules of the archive rows now also apply to `.long-row`). The row is one control (`role="button"`, Enter and Space click it) and may have a menu button (the shared `ActionMenu`). The accordion of a card (the child rows and the quiet, dashed `+N archived` row, `.long-row--muted`) and the list window of the archived children use it; the compact rows `.group-row` are gone.
- **The menu of a row in the list window** offers what can really be done with an archived card: *Open in the archive* (the click of the row) and *Remove from archive* (`POST /api/tasks/{id}/unarchive`, the card goes back on top of the lane it came from, the board takes it in, the row disappears and the count of its parent changes). There is no *Delete*: the API refuses to delete an archived card.

## Addition 3 (2026-11-28): the accordion is a container with the same gap on both sides, and its rows have an outline

The owner looked at the accordion of a card with many children and asked for two things, both about the look:

- **The rows of the accordion and of the list window have a permanent quiet outline** (`long-row--bordered`, set by the option `bordered` of `longRow`; the border colour is the `--glass-border` of the cards, hover and focus take `--glass-border-hover`). The option is set only in these two places, so the long row of other lists and the archive page keep their look; the dashed row *+N archived* keeps its dashed outline.
- **The accordion list is the container of its rows.** Its gap to the edge of the card is the padding of the card, on the left and now also on the right, and its scrollbar sits flush at its own right edge. The cause of the wider gap at the right was the structure: the accordion lay inside the content column of the card, beside the column of the delete button (17 px at the left, 53 px at the right in the browser). The accordion and the run line below it are now children of the card's grid of their own and span both columns (`grid-column: 1 / -1`); the title and the text stay in the content column. The rows are wider by the delete column and, where there is a scrollbar, use the width it leaves.

## Addition 4 (2026-11-28): the expand control and one window for all the children

The owner asked to see all the children of a card at once (a card with ten of them is hard to take in through a list of three rows), and kept the accordion as the place for a quick look:

- **The expand control** (`tasks/board.js`, an entry of the icon list `GROUP_TOOLS` in the head row of the accordion, the same `expand` icon as the control of a long text, ADR-096) is shown **only while the accordion is open and its list has a scrollbar** (`showGroupExpand` in `grouping-model.js`; the scroll test is `isScrollable` of `components/copy-model.js`, kept current by a `ResizeObserver` and by every redraw of the list). Closed, the accordion itself is the way in; with three rows or fewer there is nothing to expand. The "+N archived" row is a row of the list.
- **The list is as high as three rows** and the two gaps between them, measured from the first row (`listHeight`, set as `--group-list-max` on the list; the 12 rem of the CSS stays as the fallback while the card is not laid out): it scrolls from the fourth row on at any font size or card width.
- **One window for all the children** (`tasks/children-overlay.js`, `#children-overlay-modal`; it replaces the window of add.1): two blocks of long rows (`bordered`), the children on the board by number and, after a gap, the archived ones, the newest archived first, in the quiet style of the "+N archived" row (`long-row--muted`) but as rows that can be clicked and have the menu (*Open in the archive*, *Remove from archive*). A block that is empty is left out (`overlayBlocks`); there is no "+N archived" row inside the window. The title is *Sub-artifacts of #N Title*; Esc closes it and the focus returns to what opened it.
- **A click** on a row of the first block opens that card as a click on its card would; a click on an archived row shows the archive with the card open and *Back to board* (add.1, unchanged).
- **Three ways in, one window:** the expand control, the "+N archived" row of the accordion and the link "· N archived" of the classic view. The last two put the focus on the first archived row (the window is scrolled to its block). The window is current while it is open: the first block is drawn again from the board after each event, the archived block is read again from the server (`parent` filter, add.1).

## Addendum 5 (2026-12-02): the number in the header of an accordion

The number beside the arrow counts the children that are rows of the board, as before. When **none** of them is on the board (all children archived) it shows the number of archived children
(`grouping-model.js` `childCount`) instead of 0, which wrongly said the card had no children; its accessible name says the same. With children on the board the number is unchanged. The progress bar was
never wrong: it reads `children_total` from the server, archived children included (ADR-109, addendum of 2026-12-01).
