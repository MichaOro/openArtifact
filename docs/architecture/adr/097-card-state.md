# ADR-097: The card state: one user-defined value per card, apart from its lane

**Status:** Accepted  
**Date:** 2026-11-28  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-071](071-card-rules.md) (a condition *State is*), [ADR-058](058-activity-log-of-artifacts.md) (the activity kind `state`), [ADR-090](090-lane-ids-and-names.md) (a value is named like a lane: name or id)  
**Amended by:** [ADR-107](107-sort-rules-of-the-lanes.md)  
**Implemented in:** migration 0070, `models/board.py` (`CardState`, `Task.state_id`), `tasks/states.py`, `tasks/schemas.py`, `tasks/service.py`, `api/states.py` (`/api/board/states`, `/api/v1/states`), `api/board_tools.py` (`list_states`, `state` of `create_artifact` and `update_artifact`), `rules/catalog.py` and `tasks/card_rules.py` (the field `state`), `static/js/tasks/{state-model,state-api,states-pane,card-rules-dialog,card-rules-schema,artifact-dialog,board,main}.js`, `templates/components/card_rules_modal.html`  
**Affected chapters:** guides [API reference](../../guides/api-reference.md), [UI catalog](../../guides/ui-catalog.md)

## 1. Context

A card has a lane (where it is in the flow), a parent, and artifact fields (data that goes into the actions). The owner wants one more thing that says what a
card *is*, whatever that means to them: *Open* or *Closed*, *MVP* or *Must have*, or one of several projects. It must mean nothing to the application, be
changed by the user alone, and be something a rule can ask for (colour the cards that are in a state).

Two words are taken. In the code **`status`** is the key of the **lane** (`tasks.status`, the API's `status`); a second `status` would mean two things
in one object. And a *label* is a short word a rule draws on a card (ADR-071) or, later, a tag of which a card has several. This ADR is the single value.

## 2. Decision

- **The word.** The page says **Status** (de *Status*), as GitHub's project field does, and the owner may rename the field. In storage and in the API it is
  **`state`**: `tasks.state_id`, `state` and `state_id`, `state_name` on a card, `/api/board/states`. A reader of the code never takes it for the lane.
- **Exactly one value per card.** The values are rows of `card_states` (`id` a uuid, `name` unique ignoring case, `tone`, `position`, `is_default`); `tasks.state_id`
  points at one. The value *Open* is the only one a board starts with, and it is the default: what a new card gets (also a card made by the API, MCP or an agent).
  Every card that existed when migration 0070 ran got it. The database column is nullable only because SQLite adds a column with a foreign key that way; the application sets it for every card (also the technical cards of ADR-089).
- **Values and title belong to the user.** Add, rename, give a tone (the semantic tones of ADR-071, never a free colour), reorder, make another one the default.
  The **title of the field** (*Status* until it is renamed, 1 to 24 characters, one row of `app_settings`, key `board.state_title`) is the label of the field in the card
  window, in the board settings and in the rule builder, shown as typed in every language. A value is named in requests by its name or its id, in the order
  of the lanes' resolver (ADR-090): the exact name, the id, the name ignoring case.
- **Deleting.** A value can be deleted only while no card has it and no rule asks for it, and never the default or the last one: `409` says how many cards and rules use it.
  The database foreign key is the net when a card takes it in the meantime. There is no merge yet.
- **On the card.** The card window has a field in its rail after *Lane* (the rail reads *Lane, Status, Labels, Parent*; addition 1); a click picks a value, and the change is saved like a lane change
  and written to the history (`state`, `{from, to}`: *changed the status from Open to MVP*). A card being created remembers the choice until it is saved. An archived card is read only (ADR-071).
  The board's card shows the value as a small chip **only when the value's *Show on card* is on** (addition 2 below; before it was: only when the value is not the default).
- **In the rules.** `state` is a condition of the board's rules and of a lane's (kind choice, `is` and `is_not`): the value is a **list of ids**, so a rename changes no rule. The catalog marks the field
  `dynamic` (its options are the user's, so it cannot list them); the service that saves the rules refuses (422) one that names a value that does not exist, and the rule builder offers the values by name
  (`GET /api/board/states`). The actions stay as they are (colour, mark, archive, delete).
- **The settings.** The board's *Settings* window has two areas as tabs: *Rules* and the field (its title: *Status*). The second lists the values with a grip to reorder them (addition 3 below), their tone, *Show on card*, *Default* and a bin that is greyed
  with the reason; the title and the names are renamed in place; every change is sent at once (like the lanes) and the answer, the whole list, is drawn again; *Save* belongs to the rules and is gone on this tab.
  A lane's own settings have only the rules.
- **Interfaces.** `GET`, `POST /api/board/states`, `PUT`, `DELETE /api/board/states/{state}`, `POST /api/board/states/order`, `PUT /api/board/states/title` (mirrored at `/api/v1/states`) answer
  `{title, states}` and publish `board.states` (that answer) and `board.resync`. `state` is accepted when a card is created or changed and `state_id` and `state_name` are on every card.
  MCP has `list_states` (read only, in the read tools) and `state` on `create_artifact` and `update_artifact`; the list and the short records show `state` (the name) and `state_id`.

## 3. Consequences

- A board can be sorted in a second way without a new lane: *Status is MVP* paints the cards; the lane says where they are in the flow.
- Whether a value says something on the board is the owner's choice per value (*Show on card*, off for every value made from 2026-11-28 on), so a board that never uses the field looks exactly as before.
- A value cannot be removed while it is used. To retire one, move its cards (a bulk change by the MCP tools or the API), then delete it.
- Open: several words per card are a different object with their own tables (labels, [ADR-098](098-card-labels.md)); this one stays a single value.
- The rule builder of the lane `lane` condition sends a list for its choice field while the catalog declares `lane` as text: noticed here, left as it is (a separate question).

## 4. Additions

### Addition 1 (2026-11-28): the card window's rail

The rail's fields read **Lane, Status, Labels, Parent** (the order of the entries in `web/navigation.py`: lane 10, state 15, labels 17, parent 20); the **parent is always the last field of the group**, above the divider.

### Addition 2 (2026-11-28): *Show on card* per value

Every value has a flag `show_on_card` (migration 0072, `card_states.show_on_card`, **off** for every value that is made from then on). The board's card draws the chip of
its value **only when that flag is on**; this **replaces** the earlier rule "only a value that is not the default". The default value may be shown too (the box belongs to the value, not
to the default). The settings tab has a checkbox *Show on card* in each row, between the tone and *Default*; a change is saved at once, published as `board.states`, and every open
board draws its chips again. The card window's rail always shows the value, whatever the flag says. **The migration keeps what the board showed:** every value that is not the default
gets the flag on, the default gets it off. The flag is read and written as `show_on_card` (boolean) by `GET /api/board/states` and `/api/v1/states`, `POST` (default false), `PUT` (alone or with
the rest) and by the MCP tool `list_states`.

### Addition 3 (2026-11-28): the grip replaces the arrow buttons; the arrow component is kept on purpose

The up and down buttons of a row in the *Status* tab (and of the *Labels* tab, ADR-098) are replaced by a **drag grip at the start of the row** (`components/sortable.js`, as the agent's inputs and the
artifact fields have it): drag the row, or focus the grip and press ArrowUp / ArrowDown; the new order is saved at once through `POST /api/board/states/order` (`movedOrder(states, from, to - from)`).

**The arrow buttons are kept on purpose** as the reusable component `components/move-buttons.js` (`moveButtons({name, onMove, index, last})`: two icon buttons with the labels `common.move_up` /
`common.move_down`, `onMove(-1)` and `onMove(1)`; covered by `tests/js/move-buttons.test.mjs`). **Nothing uses it today.**

- **Reason:** on devices without mouse and keyboard (touch, the installable web app of card #94, *MVP 26*) dragging a row is hard.
- **Plan (not built):** when the board is operated by touch, the grip is hidden and drag and drop is switched off, and the arrow buttons are used instead; first in the *Status* and *Labels* tabs, then wherever a grip
  exists. That larger change belongs to card #94 or to its touch follow-up card; nothing of it exists yet.
- **The owner decided that this component is NOT part of any clean-up.** A dead-code, unused-code, Clean-Code, SOLID or architecture audit, a clean-up task and a final report must not remove, quarantine
  (`quarantine.json`) or "simplify" it; they list it as **"kept by the owner's decision"**. It is also named in `docs/guides/development.md`, "Code kept on purpose".

### Addition 4 (2026-11-28): one collection of chips on the card

The status chip and the label chips (ADR-098) are **not two groups any more but one collection** in one wrapping list (`.task-card__tags`, the same chip look and spacing; each chip carries
`data-chip-kind="state"` or `"label"`). Only a value whose *Show on card* is on and only the labels whose *Show on card* is on take part. The chips are **sorted alphabetically by their text** (case and accents ignored, numbers
by value, in the order of the page's language: `Intl.Collator`; equal texts: the status first), **then cut** after three with a dashed `+k` whose hover text names the rest, so `+k` counts only chips of this
collection. The tones of the values and labels stay. The **marks of the card rules (ADR-071)** are not part of it: they stay as they were, a separate list after the collection (`.task-card__labels`). The pure logic
(collect, sort, cut) is `static/js/tasks/card-chips.js`, tested by `tests/js/card-chips.test.mjs`; the board only draws what it answers. The earlier separate paragraph element for the status chip is gone from the card.

5. **A colour of one's own (2026-11-28).** The tone select of a value offers *Custom colour* next to the predefined tones. A custom value is stored as `tone = custom` plus the new nullable column `card_states.colour` (`#RRGGBB`, upper case; migration 0077, `ADD COLUMN` only; two facts stay in two columns instead of one encoded field, and an existing row keeps its tone). The API (`/api/board/states`, `/api/v1/states`) answers `tone` and `hex` and takes `tone: custom` with `hex` (`#RGB` or `#RRGGBB`, normalised); `custom` needs a hex, a hex needs `custom` (422 with the plain reason; on a change, a hex alone recolours a value that is custom). Shown everywhere the value shows: the chip on the card, the rail field, the settings row, the sorting order. The colour is set as the properties `--card-tone` and `--card-tone-ink` (`applyTone` in `tasks/card-marks.js`; the ink is black or white, whichever reads on the chip's soft fill, `chipInk` in `colour-model.js`); the settings use the shared colour field (`tasks/tone-choice.js`, shared with the labels).
