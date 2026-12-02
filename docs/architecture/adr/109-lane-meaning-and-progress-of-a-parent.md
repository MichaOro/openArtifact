# ADR-109: What a lane means, what it gives a card, and the progress of a parent

- **Status:** Accepted
- **Date:** 2026-11-28
- **Relates to:** [ADR-071](071-card-rules.md) (card rules, lane rules), [ADR-097](097-card-state.md) (state), [ADR-098](098-card-labels.md) (labels),
  [ADR-095](095-grouped-board-view.md) (parents and children), [ADR-108](108-pinned-cards.md) (a pinned parent stays pinned when it is moved)

## 1. Context

A board has columns that mean something: the usual ones are Backlog, In Progress and Done. The lane's name is the user's own ("Done", "Fertig", "Shipped"), so
nothing in the application knew which lane means *finished*. Without that, a parent card cannot say how far its children are, and nothing can offer to close it when
the work is done. The old *Set card as done* rule (ADR-071) only draws a card struck through, and Format has replaced it for new rules.

The owner's decisions (card #185, 2026-11-28):

> "Wir setzen eine Rule, dass wir sagen, diese Lane repräsentiert Backlog, In Progress oder Done. Und zusätzlich können wir dann auch noch sagen, dass Karten in dieser
> Lane zusätzlich auch noch vordefinierte Labels und oder den Wertstatus haben können."

> "Wenn ein Sub-Artefakt im Archiv ist, gilt es nicht automatisch als abgeschlossen. [...] Jede Karte behält ihren eigenen Zustand." The check mark "sollte nur sichtbar
> sein, wenn alle Kinder als fertig deklariert sind und ihr aktueller Zustand fertig ist", on the card in the board, so one click moves the parent into the done lane.

## 2. Decision

- **Three lane rule actions** (the lane's rules, ADR-071; not offered to the board's rules):
  - `phase` *Lane meaning*: `params.phase` is `backlog`, `in_progress` or `done`.
  - `set_state` *Set the state*: `params.state` is the id of a state of the board (ADR-097). Ids, not names, so a rename changes no rule.
  - `add_labels` *Put labels on the card*: `params.labels` are 1 to 10 label ids (ADR-098). **Replaced by `labels` (addendum 3, ADR-071 addendum 8); the old name is still read.**
  Like every card rule they may have a condition tree or none (the whole lane), and be switched off. A rule that names a state or label that does not exist is refused
  with 422 when it is saved; a state or label that a lane rule names cannot be deleted (409, the use is counted with the rules, as for a *State is* condition).
- **The phase is derived, never stored.** `CardMarks.phase` and `TaskRead.phase` give the first `phase` rule that holds for the card; `null` when none does. It is **not**
  the mark `marks.done`, which still only draws a card struck through and keeps its meaning: nothing existing changes. There is no top-level `done` field, so the two
  cannot be mixed up: a card is finished when `phase == "done"`.
- **A lane means something** only through a `phase` rule that is on and has **no condition**: `LaneRead.meaning` (and `meaning` of the MCP tool `list_lanes`). A rule with a
  condition names the phase of some cards, but never makes the lane a done lane (there would be no place to move a parent to). **Several lanes may mean done**
  (for example *Done* and *Won't do*).
- **What a lane gives a card that comes in is a stored change.** When a card **enters** the lane (a drag, `PATCH`, the MCP tool `move_artifacts`, creation in the lane,
  taking it out of the archive into it) the `set_state` and `labels` (first: `add_labels`) actions of the rules that hold are applied, with an entry in the card's history under the actor *Lane rule*
  (`system`, `lane rule`). This is done at the one place that changes a lane, in `TaskService` (`tasks/lane_entry.py`: `create`, `update` when `status` changed, `unarchive`),
  never in a caller. The first holding `set_state` rule wins; labels of all holding rules are **added, never taken off**, and a label the card has is not added twice. A rule
  that names a state or label that is gone does nothing. A state the request set itself wins over the lane's: the user asked for both. A card that stays in its lane, and a card
  in a lane whose rules were written later, are not touched (the rules act on entering, not on existing).
  A change by the rules makes the event `task.updated` (not the move-only `task.moved`), so other windows draw the state and labels.
- **The progress of a parent** is derived with one grouped pass over the children of the cards that are read: `children_total` (all direct children, an archived one included,
  technical cards not), `children_done` (the children not archived whose phase is `done`, plus the archived children whose `archived_from_status` lane means done) and `all_children_done` (`children_total > 0` and all done).
  **An archived child counts as it did when it was archived** (addendum 2026-12-01, replacing "never done" of card #185 after the live card #232 read "4 of 7" with all seven done):
  archived from a lane that means done it stays done; archived from any other lane it is not done; once taken out of the archive it counts by its current lane. **Each card keeps its own state:** a child that leaves the done lane lowers the count; the parent stays where it is.
- **The check mark** on a parent card in the board (`[data-done-task]`, the shared quiet icon button, next to the bar and "3 of 5") is shown only when
  `all_children_done`, the parent itself is not finished (its lane does not mean done, its phase is not `done`), it is not archived and the board has a done lane
  (`closeCheck` in `tasks/progress-model.js`, a pure function with its tests). One click moves the parent into the done lane through the normal move (`moveTaskTo`: the rules of
  the target lane apply, so *Set the state* and *Put labels* run); with several done lanes a small menu (`ActionMenu`) asks which one. While a run works on the parent the
  check mark is shown disabled with the reason, because a card that is being processed cannot be moved. The click does not open the card and does not start a drag.
  **Nothing makes a parent done by itself.** The same facts (`all_children_done`) are in the API and the MCP records, and the move is the `PATCH` or `move_artifacts` the caller makes.
- **The bar is the native `<progress>`** (`components/progress.js`, `.progress` in `components.css`): a read-only picture, the numbers as text beside it and in its accessible
  name. The board setting *Parent progress: bar / number / both* that the owner mentioned is **not built** (a bar with the number "3 of 5" is drawn); the counts per lane are not
  built either.
- **When a child changes, its parent is read again** in the browser (`refreshParent` in `main.js` on every `task.*` event of a card that has a parent), so the progress follows live.

## 3. Consequences

- **No migration:** the rules live in `app_settings` (`cards.rules`, JSON); the phase, the progress and the meaning are derived. `ACTIONS`, the rule schema of the lane
  (`GET /api/rules/schemas/lane`), `LaneRead` (`meaning`), `TaskRead` (`phase`, `children_total`, `children_done`, `all_children_done`) and the short records of the MCP tools grow;
  the contract test of the routes is unchanged (no route changed).
- The three tests that listed exact key sets (`test_card_rules` lane consequences, `test_lanes` and `test_lane_names` lane records, `test_board_tools` short records) name the new
  keys: these are the intended extension of this decision, not a test adapted to pass. `test_the_marks_of_many_cards_take_a_few_grouped_queries` had failed on the base (15 queries
  against its bound of fewer than 15, after the earlier features each added a grouped query) without anything having become per card; it now tests what its name says: reading the
  board with six times the cards takes the same number of queries.
- Two cards in different done lanes both count as done. A parent in a done lane whose child comes back is not moved back (each card keeps its state).

## 4. Addendum 1: the progress row

The progress row of a parent card is a grid item of the card across both columns, like the accordion of the children, so the column of the delete button does not narrow it: its left and right ends are the accordion's, the bar takes the width the number leaves, and the check mark is added at the right end (the bar yields). `tests/e2e/test_lane_meaning.py` measures the edges.

## 5. Addendum 2 (2026-11-28): the phase as a condition, where the children stand, the setting *Parent progress*

The owner released three things the verification found missing:

- **The phase is a field of the rule conditions** (`rules/catalog.py` `CARD_FIELDS`: `phase`, a choice of `backlog`, `in_progress`, `done`, operators `is` and `is_not`, label *Phase of the lane*). Its fact is
  the **meaning of the card's lane** (`lane_meaning`), not the phase mark of the card: a rule that names a phase must not depend on itself. A card in a lane that means nothing has no such fact, so a condition on it
  never holds. The facts are read from the rules only while a rule tests the field (`card_rules.load_facts(phase=...)`, like the labels).
- **Where the children stand:** a parent carries `children_by_lane`, a list of `{lane_id, lane, count, archived}` in the order of the lanes, only for lanes that hold at least one child, the archived children as a
  last entry of their own (`archived: true`, no lane id). It comes from the same grouped pass as the progress (`card_rules.progress` now answers a `Progress` with `done`, `total`, `lanes`, `archived`). The progress
  bar's tooltip tells it ("1 of 3 child cards are done. Where they stand: 1 in Backlog, 1 in Done, 1 archived") and so does its `aria-label`, so the narrow card does not grow and a screen reader reads it. The short
  records of the MCP tools carry it too.
- **The setting *Parent progress*** (a personal setting like *Board view* and *Accordions*, in the same section of the Settings page: `board_progress`): `both` (the bar and the number, the default as it was), `bar` (the
  number stays in the page for a screen reader, visually hidden) or `number`. The check mark stays in every variant and the row keeps its width. A change reaches the other windows through `settings.changed`.

## 6. Addendum 3 (2026-11-30, rewritten the same day): the lane action *Labels*

The lane action that puts labels on a card (`add_labels`, with a list of ids, at most 10, an empty list taking every label off) became **`labels`**, a matrix: `params` are
`{"labels": {"<label id>": "add" | "remove"}, "others": "keep" | "remove"}`. A label that is not in the map is kept; `others` (default `keep`) says what happens to every label of
the card that the map does not name, including labels created later. Validation: at least one effect (an `add`, a `remove` or `others: "remove"`), at most **50** entries, ids are
non-empty texts that appear once, unknown parameters are refused. The old name `add_labels` is still **read** (input, stored rules): its ids become `add`, `others: keep`, and its
empty list (which meant "remove all labels") becomes `{"labels": {}, "others": "remove"}`; only `labels` is stored and answered. `clear_state` and `clear_labels`, tried the day before,
were never released (a card always has exactly one state, ADR-097; clearing is `others: "remove"`): they are unknown actions.

When a card enters the lane (`tasks/lane_entry.py`, the one place) the rule's actions run **in the order of the list**: from the card's labels the `remove` ones are taken off, then every
label the map does not name when `others` is `remove` (before anything is added), then the `add` ones are put on, with **one history entry** `{"added": [...names], "removed": [...names]}`
of the actor *Lane rule* and only when something changed. A label id that is not defined any more does nothing; a label that any rule names (`add` or `remove`) cannot be deleted (409)
and a rule that names an unknown label is refused (422). Several rules and actions are applied one after the other, each building on what the one before left (the first holding
`set_state` wins). See ADR-071 addendum 8 for the rule with several actions and the editor (a row per label with *Add / Remove / Keep*, below it *All other labels: Keep / Remove*).

## Addendum (2026-12-02): several levels

With children of children (ADR-095 add.6, card #291) the progress stays **per card over its direct children**: `children_total`, `children_done`, `all_children_done` and `children_by_lane` are not recursive and nothing is counted twice. The Grouped view shows the progress of a card that is a row in the head of its nested accordion; the check mark stays with the cards drawn in a lane.

## Addendum (2026-12-02, card #369): a card can reach a lane by a rule

The entry rules of a lane (*Set the state*, *Labels*) also run when a card comes in by a **rule that moves it** (ADR-071 addendum 9), in the same chain: the moves of the rules are normal moves, so the state and
the labels are set before the next rule looks at the card, and that rule can move it on. A done lane (a lane that means `done`) can be the target of such a rule: the progress of a parent is derived as always
(`children_done` follows the move at once, the event `task.updated` reaches the open pages), and **nothing makes a parent done by itself** is unchanged: a parent moves by a rule only when the user wrote that rule for it.
