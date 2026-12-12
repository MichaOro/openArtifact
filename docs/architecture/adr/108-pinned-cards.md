# ADR-108: Pinned cards

- **Status:** Accepted
- **Date:** 2026-11-28
- **Amended by:** [ADR-114](114-nested-references-suggestions-and-artifact-navigation.md)
- **Relates to:** [ADR-107](107-sort-rules-of-the-lanes.md) (sort rules), [ADR-097](097-card-state.md), [ADR-071](071-card-rules.md) (archived cards are read only)

## 1. Context

A lane is ordered by hand or by a sort rule (ADR-107). Some cards matter more than the order: the owner follows them, or waits for them. A card must be able to stay at
the top of its lane whatever the lane's order, and the owner orders these cards among themselves. Pinning and moving have independent reasons (a card is pinned
to follow it, and moved to track its state), so a lane change must not unpin.

## 2. Decision

- **A pinned card is always on top.** The pinned cards are the first block of a lane, above every unpinned card, in a manual lane and in a sorted one. A sort rule
  never touches them: the browser puts the pinned cards first in the order the server gives (`position`) and sorts the rest.
- **Data.** `tasks.pinned`, boolean `NOT NULL` default `0` (migration 0078, `ADD COLUMN`; the guard views `v_guard_*` are dropped first because a table rebuild is blocked
  while a view stands on `tasks`; tested up and down with a view installed). The pinned cards are ordered among themselves by the existing `position`; a position is
  only compared inside its block, so the neighbours that count when a card is placed are those of its own block.
- **Placement (`TaskRepository._place`).** Every list orders by `pinned DESC, position`. Pinning puts the card at the **end of the pinned block**; unpinning puts it at the
  **top of the unpinned part** (in a sorted lane the browser then places it by the rule). A pinned card that moves to another lane **stays pinned** and joins the end
  of that lane's pinned block; an unpinned one lands at the top as before. A `before_id` or an end that points into the other block is **corrected to the nearest place of
  the card's own block** instead of refused: a pinned card goes at most to the end of the pins, an unpinned one at least below the last pin. (Smaller than answering
  422 for a pointer position the user cannot see.)
- **API.** `pinned` (bool) on the card read model and in `PATCH` (`null` is 422; creating makes an unpinned card unless the create request says `pinned`, see the addendum). It is an update (`task.updated`), never a
  move-only event. An archived card answers 409 `archived`. MCP: `pinned` on `update_artifact` and in the short records; `card_record` carries it. The activity has the
  entries `pinned` and `unpinned`.
- **Interface.**
  - The artifact window's rail has the entry *Pin card* / *Unpin card* in the actions group, before *Archive* (`NavActionEntry("pin", "pin", order=3)`); read only
    (disabled) for an archived card.
  - A pinned card shows the small pin (the mock pin's icon) quietly in its corner; a click on it unpins (tooltip *Unpin*).
  - **Drag and drop** (`pin-model.js` `dropPlan`, the one place of the rules): an unpinned card dragged over the pinned block opens **no gap** in it; the placeholder
    shows from the first unpinned place down and a release lands directly below the last pin (in a sorted lane where the rule puts it, in a manual lane at the top of the
    unpinned part). A pinned card is placed only inside the pinned block: over the unpinned part of its own lane the release is refused and it goes back with a hint
    (to move it elsewhere, unpin it); dragged into another lane it joins that lane's pinned block at the end (or between pins). Inside the unpinned part of a sorted
    lane a drag stays refused as in ADR-107; in a manual lane it works as before. Keyboard moves (`Alt+↑/↓`) do not leave the card's block.
  - The grouped view (ADR-095) is unchanged: the rows of an accordion keep their order.

## 3. Consequences

Pinning costs one column and one ordering key. Because a pinned card keeps its pin across lanes, a pin set long ago can surprise in a lane the owner rarely looks at;
the pin on the card makes it visible. An agent that moves cards (`move_artifacts`, rules) does not unpin them.

## Addendum: a card can be created pinned

`TaskCreate` takes `pinned` (bool, default `false`, `null` is 422), so the dialog that creates a card can make a pinned one with ONE request instead of a create and a pin. The new card
joins the **end of the pinned block** of its lane (`TaskRepository._end_of_pins`), the same place pinning an existing card puts it; an unpinned one still lands at the top of the lane.
Creating is recorded as `created` only (no extra `pinned` entry: the card was never unpinned). The Artifact node keeps creating and then pinning, as before.

## Addendum: the pin stands in the card's icon row (card #575, 2026-12-12)

The pin of a pinned card was placed by itself, a smaller button higher and further left than the bin. It is now an entry of the card's one icon row
([ADR-149 addendum 1](149-watching-a-card-keeps-what-was-missed-on-it.md)): the same size as the bin (`icon-button--sm`), no border, the shared hover, on the
same line. It is always drawn on a pinned card; at rest it is the right-most icon, and with the mouse over the card the bin comes at the right end and the pin
moves one place to the left. A click on it still unpins, without opening the card.
