# ADR-115: Flexible lane header and collapsible lanes

**Status:** Accepted
**Date:** 2026-11-29
**Supersedes:** —
**Superseded by:** —
**Amends:** [ADR-107](107-sort-rules-of-the-lanes.md) (the mark of a sorted lane becomes one configurable header element), [ADR-092](092-reorder-the-lanes.md) (the header's icons are one flexible list)
**Implemented in:** step 3 (overflow): `static/js/tasks/lane-header.js` (`fit`, the popup), `lane-header-model.js` (`fitMode`, `reservedTitle`), `templates/components/lane.html`; step 2 (header): `tasks/lane_header.py`, `api/lane_header.py`, `tasks/schemas.py`, `tasks/service.py`, `static/js/tasks/lane-header-model.js`, `lane-header.js`, `header-pane.js`, `lane-header-api.js`, `card-rules-dialog.js`; step 1 (collapse): `alembic/versions/0084_lane_collapsed.py`, `models/board.py` (`Lane.collapsed`), `tasks/lanes.py`, `tasks/schemas.py`, `static/js/components/card-id-model.js`, `card-id-icon.js`, `static/js/tasks/lane-collapse-model.js`, `board.js`, `templates/components/lane.html`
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
- **Strip.** `lane--collapsed`: the header shows the expand arrow, the turned name and the card count, the cards give way to a vertical list of number icons (`.lane__strip`). The icons are the cards the lane
  draws now, in the lane's order (pinned first, sorted lanes as sorted); a card the search or the Grouped view hides is not an icon (but see the lines below: it still counts for them). The widths are CSS only
  (`components.css` `.board`, a flex row): a lane with the class `lane--collapsed`, which the server renders, has the fixed width `--lane-collapsed-width`; the other lanes share the rest (a third of
  the board each while none is collapsed, up to three lanes). No script sets a width; folding a lane only toggles the class. (First version: a `grid-template-columns` written by `lane-collapse-model.js` `trackList`; replaced, see ADR-011 update 2026-12-19.)
- **Icon.** Catalog component `card-id-icon` (a button, `components/card-id-icon.js`, `forms.css`): it opens the card as a click on the card does (`board.onOpenRow`), the tooltip is `#12 Title`.
  `card-id-model.js` (pure) gives the lines: `idRows(1001)` is `1` over `001`, `123456` is `123` over `456`, `1234567` is `1`, `234`, `567`. The `#` stands in the first column of every line that
  has digits and the digits are right-aligned in three columns, for one line as for many: the icons read alike, and a one-line `#7` is the same picture as the last line of `#1007`.
  A shorter number of a lane with many lines leaves its first lines empty and keeps the right edge. Every icon of a lane has the lines of the highest number of ALL the cards of the lane, also those a search or the Grouped view hides (`board.js` `#renderStrips` computes the layout over every card the lane holds, not only the drawn ones): a search or a grouping never changes the lines, so nothing jumps. The size changes only when a lane gets its first number with four digits.
- **Drag and drop.** A card dropped on the strip of a collapsed lane joins the lane at its end (or where the sort rule puts it); the lane's hidden list takes part in the drag as before. Tested.
- **The count in the strip.** A folded lane always shows its card count (it is not a configurable element there: the setting only hides it in the expanded header, the strip says how many cards the lane holds, as the card asks). **Not offered:** the add button while a lane is folded (unfold it first). The lane's context menu is visible and usable in the strip (measured in the review).

## 5. The configurable header (step 2)

- **Elements.** The card count, the sort mark (shown for a sorted lane), *Add* and the collapse arrow. The lane's context menu is not configurable and always there. Today's header had the count, the sort mark, *Add* and the menu (the grip belongs
  to the reorganize mode); no other icon has been added since. The context menu is the icon that opens the lane's menu (Rename, Settings, Delete): the owner calls it the settings icon.
- **Default and override, like the sort rules (ADR-107).** One JSON row in `app_settings` (`board.lane_header`, no migration): `default` (all four elements, shown unless switched off) and, keyed by the lane's uuid, the choices a lane made
  itself; a lane that decides nothing follows the default, so a change of the default reaches every lane without a choice of its own for that element. `GET`/`PUT /api/board/lane-header` and `/api/v1/lane-header`, the event `board.lane_header`,
  422 for an unknown lane, a lane named twice, a value that is not a boolean and an element that does not exist (the menu). Everything is shown until the owner switches something off.
- **Settings.** A new area *Lane header* in the board's settings (the default: one row per element with a small select, *Show* or *Hide*) and in a lane's settings (the override: *Board settings (shown|hidden)*, *Show*, *Hide*; the effective value of the default stands in the first option's text), changed on the spot like *Sorting*, the same
  `board.lane_header` event keeps both in step. The rows are STACKED, one per element, the labels in one column and the selects in the next (a grid of two `max-content` columns), so the window stays as narrow as it can. The rows are drawn from `ELEMENTS` of `lane-header-model.js`, the list the header itself uses: a new configurable element appears in the pane without a change to it. The select is the shared select in its **small size** (`select.field__control--sm`, `forms.css`); no new pattern.
- **Nothing gets lost.** The configuration is the DIRECT visibility. What the header does not show directly (switched off, or folded away for lack of room) is offered by the lane's context menu: *Add artifact* and *Collapse the lane*. The count is information
  only; the sorting is in the lane's settings; a collapsed lane always shows its expand arrow and its count in the strip, whatever the setting, so it cannot get stuck (a hidden arrow only means the header has no way to collapse an expanded lane).
- **One flexible list.** The header's icons are one `IconList` (`components/icon-list.js`; the brief names `status-bar-model.js`, which in this repository is `icon-list-model.js`, the model every flexible icon list uses): fixed order, only active entries drawn, no gap, anchored at the right, shared hover.
  Not done in this step: the load of the page draws every element until the configuration has arrived (a short moment for a lane that hides something).

## 6. When the room is short: all or nothing (step 3)

- **One popup, not a row of leftovers.** When the configured elements do not fit beside the title's reserve and the menu, ALL of them (count, sort mark, Add, collapse arrow) leave the header together and appear as the items of ONE popup that opens from one small icon (the
  *fold* icon); only the context menu stays outside. The popup is the shared `ActionMenu`; its items call the element's own handler (`click()` on the hidden button), so Add, the sorting and the collapse do what they always did, and the count is an information row
  (*3 artifacts*). When the room is back the elements are back: the choice is made from the measured width on every change of it (a `ResizeObserver` on the header), of the title or of the count; nothing is stored.
- **The order of the room.** First the title's minimum (its first four characters and the ellipsis, measured in the real font, plus the dot before it), then the context menu, then the rest decides (`fitMode` in `lane-header-model.js`): all elements fit beside them (`inline`), else the fold icon fits (`fold`), else
  not even that (`bare`: the lane's context menu offers *Add artifact* and *Collapse the lane*, so nothing is lost). The title is never made smaller than its minimum to show icons; it keeps being cut by the ellipsis it always had (the CSS `text-overflow`; the owner writes it as "..").
  Note: with room for the minimum and all icons the title is shortened to its minimum and the icons stay; the owner's order of reserve is followed to the letter.
- **The fold icon is the existing `grid` icon** (four small squares: "more things here"). Reasons: it is clearly different from the context menu's three dots (`more`), which stays beside it; the eye means *observe* in this application; `settings` is the lane's own settings; `filter` and `list` read as searching and lists.
- **One list.** The fold icon is an entry of the header's `IconList` (`LANE_TOOLS`) like the others: fixed order (count, sort, add, collapse, fold, menu), only active entries drawn, anchored at the right, the list grows to the left.

## 7. Not verified, not done

- Known exception: in the narrowest case (`bare`: not even the fold icon fits beside the reserved title and the menu) the title may fall below four characters, because the room is then given to the menu and the CSS ellipsis cuts the title; covered by the JS model test (`fitMode` returns `bare`) only, not by a browser test.
- Verified in the Chromium of the browser tests only: no real look at other viewport sizes, no touch, no Firefox/Safari. The fold decision was tested by setting the lane width (`--lane-track`) from 12 to 40 rem, not by resizing the window.
- A lane whose header hides something draws every element for a moment at the load of the page (the configuration arrives with the first request).
- The title's ellipsis is the CSS one; a literal ".." instead of the single ellipsis character was not built.
- Lane rules like *hide after N days* or traffic lights are later work (not part of this card).
- Migration 0084: another work stream may also add a migration after 0083; the later one renumbers.

## 8. Addendum 1: reordering the icons of a collapsed lane (card #222)

- **One order, one mechanism.** The icons of a collapsed lane are dragged to reorder the cards, with no second order and no second sorting code. `CardDragController` (`tasks/dnd.js`, the code that moves the cards) takes the strip's entry (`li[data-task-id]` in `[data-lane-strip]`) as a handle for the real card: the REAL card is moved in the lane's hidden list while the pointer is read on the icons, `board.refreshStrips()` draws the strip again from the list after every move (the icons keep their elements), and the drop goes through the same `onDrop` and `moveTaskTo` as a card's drop: the same `PATCH /api/tasks/{id}` with the position, the same optimistic move, the same error message and the same return to the old place when the save fails. The gap is the placeholder icon (the dragged icon at 35 % opacity, the same state as a dragged card), the ghost is a copy of the icon that takes the size (`--id-cols`, `--id-rows`) and colour of its list and lane.
- **Same rules as the expanded lane.** `dropPlan` (`pin-model.js`) decides over the same task list: a lane with a sort rule (ADR-107) refuses the drag inside it (the icon goes back, notice *This lane is sorted by a rule*), pinned cards stay the first block (an unpinned icon never lands among the pins, a pinned one only among the pins, else back with the notice of the cards). Moving an icon out onto another lane needs no extra code and works like a dragged card does (not required by the card; tested).
- **Click and drag.** The click on the icon opens the card as before; after a drag the click is swallowed by the same `justDragged` guard as for cards, so a drag does not open the card.
- **ADR-115 unchanged:** the layout of the strip (size, lines by the highest number) and the drop of a card onto the strip are untouched; the only CSS is `touch-action: pan-y` for the icon entry, like a card.
- **Keyboard.** Alt+Up / Alt+Down (reorder) and Alt+Left / Alt+Right (to the neighbouring lane) on a focused icon do what they do on a focused card, and the focus returns to the icon. Enter and Space stay the button's own click (open). Known exception: Delete is not offered on an icon (the card is open for it).
- **Not verified:** touch (the long press and the sideways swipe of cards are the same code path, but no touch device or emulation ran; a vertical swipe on an icon scrolls the lane, as on a card), the real look of the ghost icon (no screenshot judged), Firefox and Safari.

## 9. Addendum 2: the dragged card takes the shape of the lane under the pointer (card #223)

- **One ghost, two shapes.** `CardDragController` (`tasks/dnd.js`) keeps ONE ghost at the pointer and gives it the shape of the lane under it: the clone of the card over an expanded lane (as wide as a card of that lane), the clone of the card's icon in the strip of a collapsed lane (size from `--id-cols` / `--id-rows` of that strip, colour of that lane; no new look, the clone is the component's own element). Where the pointer crosses a lane border the new shape fades in (opacity, `--transition-fast`) while the old one, now `task-card--ghost-out`, fades out and is removed; with `prefers-reduced-motion` the global rule of `base.css` shortens the fade to nothing, so the shape only switches. Outside all lanes the ghost keeps its shape. Each shape keeps its own grip point (the pointer holds the card where it was picked up; an icon is held in its middle; a card picked up from an icon is held near its top left).
- **The gap has the lane's shape.** Over an expanded lane the real card moves live (its faded placeholder); over a collapsed lane the real card moves in the hidden list and the strip's entry for it is the gap (`task-card--placeholder`, set after every `refreshStrips`). The pointer over a collapsed lane is read on the strip's entries (before, only the own lane's strip was read, so an icon or card dropped on another collapsed lane always landed last). All six combinations of the card's table use this one path and the same `dropPlan`, `onDrop` and `moveTaskTo`: the same storage of the position, the refusal inside a sorted lane, the pinned block, the return to the old place with the same message, and the click that opens a card while a drag does not.
- **Not verified / known exceptions:** touch (same code path, no touch device or emulation ran for the shape change), the real look of the cross-fade (no screenshot judged), Firefox and Safari; keyboard moves (Alt+arrows) have no ghost and so no shape; a card that a search hides has no icon, so over a collapsed lane the ghost keeps its shape until a gap exists.
