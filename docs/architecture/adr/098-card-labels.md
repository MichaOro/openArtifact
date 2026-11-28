# ADR-098: Card labels: any number of stored, user-defined words per card, apart from the marks of the rules

**Status:** Accepted  
**Date:** 2026-11-28  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-071](071-card-rules.md) (a condition *Has label*; the rule action `label` is called a *mark* on the page), [ADR-058](058-activity-log-of-artifacts.md) (the activity kind `labels`), [ADR-090](090-lane-ids-and-names.md) (a label is named like a lane: name or id)  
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
- **On the board.** A card draws its labels as chips between the state chip and the marks: a tinted fill and the tone's border (the marks stay outlined), the
  first three, then a dashed `+k`. The Grouped view's rows and the overlay do not show them.
- **The settings.** The board's *Settings* window has a third area, *Labels*, next to *Rules* and the state: the labels with their tone, how many cards carry
  each, up and down, a bin, and the last row adds one; names are renamed in place; every change is sent at once. **Deleting:** while a **rule** asks for the label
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
