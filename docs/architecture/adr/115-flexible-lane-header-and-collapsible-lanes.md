# ADR-115: Flexible lane header and collapsible lanes

**Status:** Accepted
**Date:** 2026-11-29
**Supersedes:** —
**Superseded by:** —
**Amends:** [ADR-107](107-sort-rules-of-the-lanes.md) (the mark of a sorted lane becomes one configurable header element), [ADR-092](092-reorder-the-lanes.md) (the header's icons are one flexible list)
**Implemented in:** step 1 (collapse): `alembic/versions/0084_lane_collapsed.py`, `models/board.py` (`Lane.collapsed`), `tasks/lanes.py`, `tasks/schemas.py`, `static/js/components/card-id-model.js`, `card-id-icon.js`, `static/js/tasks/lane-collapse-model.js`, `board.js`, `templates/components/lane.html`
**Affected chapters:** guides [UI catalog](../../guides/ui-catalog.md), [API reference](../../guides/api-reference.md)

## 1. Context

Card #213 asks for a lane header whose elements the owner chooses (card count, sort mark, add, collapse; the lane's context menu always stays), for lanes that fold to a
strip of small card icons, and for an overflow popup when the header is too narrow. The text of the card on the board is cut at 10,000 characters in the middle of its fifth
section. **The owner's clarification of 2026-11-29 fills the missing part and, where it differs, overrides the card.** It is the basis of this ADR.

## 2. Assumptions, because the card text was cut

The card is cut after "Sobald ausreichend Platz vorhanden ist, kön…". Derived from sections 1 to 5, the repository and the clarification:

- Once there is room again, the elements return to the header (the popup is empty and its icon goes). The choice is made from the real width on every resize, nothing is stored.
- The configuration is stored and shown like the sort rules: a board default, a lane's own override, the lane inheriting what it does not set.
- Nothing of the cut part (persistence, acceptance criteria, tests, documentation) is known; the tests and the documentation of this ADR are the ones the brief of the task asks for.

## 3. Decisions of the owner (they override the card where they differ)

| Topic | Card text | Decision |
|---|---|---|
| Icon size (section 2.2) | size by the digits of the lane's highest number | **Revoked.** One width for every icon, room for three digits. Only the lines follow the lane's highest number (four digits or more: groups of three from the right, one per line) |
| Collapsed width | "narrow" | As wide as the collapsed main navigation: `--lane-collapsed-width` is `--sidebar-width-collapsed` |
| Where the collapsed state lives | "if possible in the existing persistence" | On the server with the lane, so every device shows the same |
| Overflow (section 5) | extra actions go into a popup | All or nothing: all configurable elements move together into one popup, only the context menu stays outside |
| Title | not cut too much | Keeps at least its first 4 characters and the ellipsis |
| Collapse control | always available | One of the configurable elements |

## 4. Collapse and card icons (step 1)

- **State.** `lanes.collapsed` (migration 0084, a column with a default, added in place: no rebuild). `PUT /api/lanes/{status}` takes `collapsed` (a strict boolean, alone or with title and style),
  `GET /api/lanes` returns it; the change publishes `board.lanes` like every lane change, so other devices follow. Folding is a view: no card is written, no card event is sent.
  Other places considered: the browser's storage (per device: refused by the owner), `app_settings` rows like the sort rules (a second place for a property of one lane).
- **Strip.** `lane--collapsed`: the header shows the turned name and the expand arrow, the cards give way to a vertical list of number icons (`.lane__strip`). The icons are the cards the lane
  draws now, in the lane's order (pinned first, sorted lanes as sorted); a card the search or the Grouped view hides is not an icon. The grid gets one track per lane
  (`lane-collapse-model.js` `trackList`): `--lane-track` (the board's own width) or `--lane-collapsed-width`. The other lanes take the room.
- **Icon.** Catalog component `card-id-icon` (a button, `components/card-id-icon.js`, `forms.css`): it opens the card as a click on the card does (`board.onOpenRow`), the tooltip is `#12 Title`.
  `card-id-model.js` (pure) gives the lines: `idRows(1001)` is `1` over `001`, `123456` is `123` over `456`, `1234567` is `1`, `234`, `567`. The `#` stands in the first column of every line that
  has digits and the digits are right-aligned in three columns, for one line as for many: the icons read alike, and a one-line `#7` is the same picture as the last line of `#1007`.
  A shorter number of a lane with many lines leaves its first lines empty and keeps the right edge. Every icon of a lane has the lines of the lane's highest number: the size changes only when a lane gets its first number with four digits.
- **Drag and drop.** A card dropped on the strip of a collapsed lane joins the lane at its end (or where the sort rule puts it); the lane's hidden list takes part in the drag as before. Tested.
- **Not done:** the context menu and the add button are not usable while a lane is folded (unfold it first).
