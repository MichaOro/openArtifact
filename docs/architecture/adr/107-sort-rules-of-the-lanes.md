# ADR-107: Sort rules of the lanes: a view over the positions, kept in the settings

**Status:** Accepted
**Date:** 2026-11-28
**Supersedes:** —
**Superseded by:** —
**Amends:** [ADR-071](071-card-rules.md) (the board's settings get a fourth area), [ADR-097](097-card-state.md) and [ADR-098](098-card-labels.md) (their values can be put in a custom order)
**Amended by:** [ADR-115](115-flexible-lane-header-and-collapsible-lanes.md)
**Implemented in:** `tasks/sorting.py`, `api/sort.py`, `tasks/card_rules.py` (`lane_since`), `tasks/service.py` (`sort_rules`, `replace_sort_rules`), `api/board_tools.py` (`get_sort_rules`), `static/js/tasks/sort-model.js`, `sort-pane.js`, `sort-api.js`, `board.js`, `dnd.js`
**Affected chapters:** guides [API reference](../../guides/api-reference.md)

## 1. Context

A lane keeps its cards in the order the user gave by dragging (`tasks.position`). Owners also want lanes that order themselves: by title, by status, by
labels, by how long a card has been in the lane.

## 2. Decision

- **A sort rule is a view.** It never writes `position`: the order the user gave stays and comes back when the lane returns to *Manual order*. A tie in
  the criteria falls to the position, then to the number.
- **Model.** The board has a default (`manual` or `rule`); a lane has `default` (take the board's), `manual` or `rule`. A rule is an ordered list of criteria
  (`title`, `number`, `state`, `labels`, `updated`, `created`, `in_lane`), each `asc` or `desc`, used once. A card without a value (no label, no state) is last in
  both directions. The criteria are kept when the mode goes back to `manual`.
- **Custom order for state and labels.** `order` lists value ids first to last; values not listed follow in the order of the settings; ids that no longer
  exist are ignored on read. A card with several labels counts with the label that comes first in that order. Titles are compared by locale, ignoring case and accents, numbers by value.
- **Storage: no migration.** One JSON row in `app_settings` (`board.sort`), lanes keyed by their uuid; a deleted lane's entry is ignored. `PUT` replaces the
  whole set, a lane not listed takes the board default; 422 with a plain reason for unknown modes, criteria, directions, lanes, duplicates and an `order` on a criterion that has none.
- **`lane_since`** on every card read: the latest time the card entered its lane (activity `lane`, `created`, `unarchived`), else its creation; one grouped query per list.
- **Surface.** `GET`/`PUT /api/board/sort` and `/api/v1/sort`, the event `board.sort`, the read-only MCP tool `get_sort_rules`. The browser orders the sorted lanes and shows a
  small *sort* icon in the lane header with the rule in words; inside a sorted lane a drag is refused with a notice, a card dropped into it stands where the rule puts it.
- **Settings.** A fourth area *Sorting* (changes apply on the spot like *Status* and *Labels*): the board default and the lanes on the left, the mode and criteria (grip, direction, bin, add) on the right.

## 3. Consequences

Sorting costs nothing in the data and is reversible. Rules reference ids in a JSON row, so there is no referential integrity: stale ids are dropped on read.

## Addendum 1 (2026-11-28): pinned cards, three criteria, the editor in the lane's settings

- **Pinned cards** ([ADR-108](108-pinned-cards.md)) are the first block of a lane and are never sorted: the comparison puts them first in the order of their
  `position`, then applies the rule to the others. A drag of an unpinned card inside a sorted lane stays refused; a pinned card can still be ordered among the pins.
- **Three criteria** join the list: `waiting` (*Waiting for you*: a card with an open question first when ascending, `open_questions`), `running` (*Running now*:
  a card that is being processed first when ascending; this is live state of the page, so a lane sorted by it follows the runs without a reload) and `last_activity`
  (*Last activity*: the newest of the card's activity, comments and last change, the moment the card rule fact *time since the last activity* counts from; `last_activity`
  is on the card read model, one grouped pass together with `lane_since`). A card without that moment is last in both directions. *Parent* and *Pipeline / Stage /
  Action* are not criteria.
- **The editor is one component** (`tasks/sort-editor.js`) used by the *Sorting* area of the board's settings (`sort-pane.js`, all lanes) and by a *Sorting* area of
  the lane's own settings (`lane-sort.js`: this lane, with the board's default shown as a hint). Both draw the same saved set and redraw on every change and on the
  `board.sort` event, so a change in one place shows in the other.
- **Fix:** the menu of *Add criterion* did not open: the shared `ActionMenu` drew an icon for every entry and threw for an entry without one. An entry may now have no icon.

## Addendum 2 (2026-11-28): the mark of a sorted lane is a third way in

- The small sort icon in the header of a sorted lane is a button (the shared `icon-button`, keyboard reachable). It opens the *Lane settings* of that lane on the *Sorting* area (`CardRulesDialog.open(scope, lanes, { tab: "sorting" })`); its tooltip names the rule and says that it opens the sorting. So the sorting of a lane is reached from the lane's menu (*Settings*), from the board's settings and from this mark. A lane without a rule shows no mark (unchanged).
- It is the same button as the "+" beside it (owner, 2026-11-28): the same size (`icon-button--sm`) and the one subtle look of the lane header (`.lane__sort, .lane__add, .lane__menu`), not a smaller, bordered icon of its own. A browser test compares the two in the idle, hover and focus states.

## Addendum 3 (2026-11-28): the criterion *Phase*

The verification of card #185 found that the phase of a lane (ADR-109) could not be sorted by; the owner released it. `phase` is a criterion like the status: its value is the card's `phase`
(`backlog`, `in_progress`, `done`; a card in a lane that means nothing has none and is last in both directions) and it has a **custom order** of the three fixed words (the ids are the words
themselves: `order: ["done", "backlog"]`; what is not named follows in the default order backlog, in progress, done; a word that is not one of the three is a 422, `tasks/sorting.py` `CUSTOM`,
`PHASES`). The Sorting tab offers it through *Add criterion* and lists the three values with the grip like the values of the status (`static/js/tasks/sort-model.js`, `sort-editor.js`).
