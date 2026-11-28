# ADR-097: The card state: one user-defined value per card, apart from its lane

**Status:** Accepted  
**Date:** 2026-11-28  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-071](071-card-rules.md) (a condition *State is*), [ADR-058](058-activity-log-of-artifacts.md) (the activity kind `state`), [ADR-090](090-lane-ids-and-names.md) (a value is named like a lane: name or id)  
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
- **On the card.** The card window has a third field in its rail, between *Lane* and *Parent*; a click picks a value, and the change is saved like a lane change
  and written to the history (`state`, `{from, to}`: *changed the status from Open to MVP*). A card being created remembers the choice until it is saved. An archived card is read only (ADR-071).
  The board's card shows the value as a small chip **only when it is not the default**: every card has one, and the default says nothing.
- **In the rules.** `state` is a condition of the board's rules and of a lane's (kind choice, `is` and `is_not`): the value is a **list of ids**, so a rename changes no rule. The catalog marks the field
  `dynamic` (its options are the user's, so it cannot list them); the service that saves the rules refuses (422) one that names a value that does not exist, and the rule builder offers the values by name
  (`GET /api/board/states`). The actions stay as they are (colour, mark, archive, delete).
- **The settings.** The board's *Settings* window has two areas as tabs: *Rules* and the field (its title: *Status*). The second lists the values with their tone, *Default*, up and down and a bin that is greyed
  with the reason; the title and the names are renamed in place; every change is sent at once (like the lanes) and the answer, the whole list, is drawn again; *Save* belongs to the rules and is gone on this tab.
  A lane's own settings have only the rules.
- **Interfaces.** `GET`, `POST /api/board/states`, `PUT`, `DELETE /api/board/states/{state}`, `POST /api/board/states/order`, `PUT /api/board/states/title` (mirrored at `/api/v1/states`) answer
  `{title, states}` and publish `board.states` (that answer) and `board.resync`. `state` is accepted when a card is created or changed and `state_id` and `state_name` are on every card.
  MCP has `list_states` (read only, in the read tools) and `state` on `create_artifact` and `update_artifact`; the list and the short records show `state` (the name) and `state_id`.

## 3. Consequences

- A board can be sorted in a second way without a new lane: *Status is MVP* paints the cards; the lane says where they are in the flow.
- The default value says nothing on the board, so a board that never uses the field looks exactly as before.
- A value cannot be removed while it is used. To retire one, move its cards (a bulk change by the MCP tools or the API), then delete it.
- Open: several words per card are a different object with their own tables (labels, [ADR-098](098-card-labels.md)); this one stays a single value.
- The rule builder of the lane `lane` condition sends a list for its choice field while the catalog declares `lane` as text: noticed here, left as it is (a separate question).
