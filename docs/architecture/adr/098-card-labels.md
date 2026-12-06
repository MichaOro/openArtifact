# ADR-098: Card labels: any number of stored, user-defined words per card, apart from the marks of the rules

**Status:** Accepted  
**Date:** 2026-11-28  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-071](071-card-rules.md) (a condition *Has label*; the rule action `label` is called a *mark* on the page), [ADR-058](058-activity-log-of-artifacts.md) (the activity kind `labels`), [ADR-090](090-lane-ids-and-names.md) (a label is named like a lane: name or id)  
**Amended by:** [ADR-107](107-sort-rules-of-the-lanes.md)  
**Implemented in:** migration 0071, `models/board.py` (`CardLabel`, `TaskLabel`), `tasks/labels.py`, `tasks/schemas.py`, `tasks/service.py`, `tasks/card_rules.py` (the fact `label`), `rules/tree.py` (`has`, `has_not`), `api/labels.py` (`/api/board/labels`, `/api/v1/labels`), `api/board_tools.py` (`list_labels`, `labels`), `static/js/tasks/label-*.js`, `labels-pane.js`, `board.js`, `artifact-dialog.js`, `main.js`  
**Affected chapters:** guides [API reference](../../guides/api-reference.md), [UI catalog](../../guides/ui-catalog.md)

## 1. Context

A card has a lane (where it is in the flow), one state (ADR-097: what it *is*, one value), a parent, and artifact fields (data that goes into the
actions). The owner wants one more thing, modelled on GitHub's labels: short words a card can carry **several** of (*Needs review*, *Bug*, the name of a
project), set **by hand** on the card, shown on the board, and something a rule can ask for.

The word *label* was already taken. A rule's action `label` (ADR-071) draws a chip on the card that nobody stored: the rules compute it on every read from
the facts of the moment. Two kinds of chips with one name would mean two things on one card.

## 2. Decision

- **The word.** On the page and in the API a **label** is the stored one. What a rule's action draws is a **mark**: the action is *Add a mark* (de
  *Markierung hinzufügen*), its text field *Mark text*, the rule's phrase *Mark cards where*. Nothing is renamed in storage or in the API: the action key
  stays `label`, the computed chips stay `marks.labels` of a card; only the words of the page change.
- **Any number per card, and none to start with.** The labels are rows of `card_labels` (`id` a uuid, `name` unique ignoring case, 1 to 24 characters like the
  text of a mark, `tone`, `position`); which card carries which is a row of `task_labels` (composite key, both sides `ON DELETE CASCADE`, an index on
  `label_id`). A board starts with no label: nothing is seeded, nothing is migrated, `tasks` is not touched.
- **Tones only from the rules' set.** `tone` is one of the semantic tones of ADR-071 (green, red, yellow, blue, neutral), never a free colour, so both
  themes stay readable. GitHub's free colours are not copied.
- **Set by hand, by name or id.** The card window has a rail field after the state: a click opens a list with one option per label, a check says which the
  card carries, a click switches one on or off, and the list **stays open** (a card carries any number). Each click is saved at once as the whole set of the card
  and written to the history (`labels`, `{added, removed}`: *put the label “Bug” on the card*). The API and MCP take `labels` on create and update, each a name or an id
  (the order of the lanes' resolver: the exact name, the id, the name ignoring case); an update **replaces the whole set** (`[]` takes them all off, `null` is
  refused), a name that is not defined is **refused (422) naming it** and none is ever made by naming it. An archived card is read only (ADR-071): its labels
  stay and a change is `409 archived`.
- **On the board.** A card draws the labels whose *Show on card* is on (addition below) as chips of **one collection together with the status chip** (sorted alphabetically by text, then cut: [ADR-097](097-card-state.md) addition 4), before the marks: a tinted fill and the tone's border (the marks stay outlined), the
  first three, then a dashed `+k`. The Grouped view's rows and the overlay do not show them.
- **The settings.** The board's *Settings* window has a third area, *Labels*, next to *Rules* and the state: the labels with their tone, how many cards carry
  each, *Show on card*, a grip to reorder them (the arrow buttons are kept as `components/move-buttons.js`, see [ADR-097](097-card-state.md) addition 3), a bin, and the last row adds one; names are renamed in place; every change is sent at once. **Deleting:** while a **rule** asks for the label
  the bin is greyed with the reason and the API says `409` with the number of rules; while **cards** carry it the first click asks, in the row, naming the number
  of cards (*Idea is on 1 card. Delete it and take it off those cards?*), and only the confirmation deletes and takes it off (`DELETE ... ?confirm=true`; without
  it the API says `409` with the number of cards). The label that is taken off by this is not written into those cards' histories.
- **In the rules.** `label` is a condition of the board's rules and of a lane's (kind choice, `has` and `has_not`): the value is a **list of ids**, so a rename
  changes no rule; `has` holds when the card carries **any** of the named labels, `has_not` when it carries **none** of them (a card without any label holds
  `has_not`). The service that saves the rules refuses (422) a label that does not exist. The fact `label` (the ids a card carries) is read with **one more grouped
  query** for all cards, and **only while a rule that is on asks about labels**; without such a rule nothing is queried and the statement count of the marks is unchanged.
- **Interfaces.** `GET`, `POST /api/board/labels`, `PUT`, `DELETE /api/board/labels/{label}`, `POST /api/board/labels/order` (mirrored at `/api/v1/labels`) answer
  `{labels}` and publish `board.labels` (that answer) and `board.resync`. A card says `labels` (`[{id, name, tone}]`, in the order of the label list); `GET /api/tasks`
  and `/api/v1/artifacts` take `label=<name|id>` (repeat it: the card must carry all of them; `X-Total-Count` follows). MCP has `list_labels` (read only, in the read tools),
  `labels` on `create_artifact` and `update_artifact`, `labels` as a filter of `list_artifacts`, and `labels` (the names) in the brief records.

## 3. Consequences

- A board can be sorted a third way without a new lane or state: *Label has Bug* paints the cards, a card says what it needs next in words of its own.
- Marks (computed) and labels (stored) look different on the card and are named differently on the page; the rules can colour or mark by label.
- Deleting a label that cards carry loses that information without a trace in the cards' histories; the confirmation names the number of cards.
- Open: a label cannot yet be put on many cards at once (a bulk change by the API or MCP); the labels are not searched by the board search (title and number only);
  there is no merge of two labels.

## 4. Additions

### Addition 1 (2026-11-28): *Show on card* per label and the grip

Every label has a flag `show_on_card` (migration 0072, `card_labels.show_on_card`, **off** for every label made from then on; the migration sets it **on for every label that existed**, as the board drew all of
them before). The board's card draws **only the labels whose flag is on**: the first three of those, then a dashed `+k` that counts only those (its hover text names them). A card whose labels all have the flag off shows no
label chips; the card window's rail and picker always show all of them. The settings tab has a checkbox *Show on card* in each row after the tone; a change is saved at once and published as `board.labels`. The flag is
`show_on_card` in `GET /api/board/labels` and `/api/v1/labels`, in `POST` (default false), in `PUT` (alone or with the rest) and in the MCP tool `list_labels`.

The rows are ordered by a **grip** (`components/sortable.js`: drag, or ArrowUp / ArrowDown on the focused grip), not by arrow buttons any more; the arrow buttons are **kept on purpose** as the unused component
`components/move-buttons.js`, with the reason and the rule for audits in [ADR-097](097-card-state.md) addition 3.
The rail reads *Lane, Status, Labels, Parent* (the parent last of the group, [ADR-097](097-card-state.md) addition 1). The status chip and the label chips are one alphabetically sorted collection on the card
(ADR-097 addition 4); the `+k` counts only the chips of that collection.

5. **A colour of one's own (2026-11-28).** Same as for the status values ([ADR-097](097-card-state.md) addition 5): *Custom colour* in the tone select, `tone = custom` with `hex` in `card_labels.colour` (migration 0077), `hex` on a label and on the labels a card carries (`labels[].hex`), the same validation in `/api/board/labels` and `/api/v1/labels`, the chip, the picker dot, the settings row and the sorting order draw it through `applyTone`.
