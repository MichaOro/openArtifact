# ADR-071: Card rules

**Status:** Accepted  
**Date:** 2026-11-25  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-036](036-ui-conventions-and-lane-settings.md) (the lane style *finished* becomes a rule), [ADR-052](052-retention-rules-and-rule-builder.md) and [ADR-060](060-guards.md) (the same rule model, a third and fourth use)  
**Amended by:** [ADR-079](079-openartifact-mcp-tool.md), [ADR-097](097-card-state.md), [ADR-098](098-card-labels.md), [ADR-107](107-sort-rules-of-the-lanes.md), [ADR-145](145-the-action-notify-tells-that-a-rule-was-executed.md), [ADR-180](180-the-archive-is-filtered-ordered-and-paged-on-the-server.md) (the archive filtered, ordered and paged on the server)  
**Implemented in:** `tasks/card_rules.py`, `tasks/rule_moves.py` (the action *Move card to lane*, addendum 9), `tasks/card_sweeper.py`, `rules/catalog.py` (`lane`, `board`), `tasks/service.py`, `api/card_rules.py`, `models/board.py` (`Task.archived_at`), migration `0058`  
**Affected chapters:** guides [api-reference](../../guides/api-reference.md), [concepts](../../guides/concepts.md)

## 1. Context

A lane could only be switched to *finished* (its cards struck through). The owner wants what the retention rules do for executions, for
cards: *when* a condition holds, *then* something happens to the card, at a lane and for the whole board: set a card as done, hide it
after a time, delete what has been hidden for weeks, give it a label (like the chip *Draft*) or a colour by how long it has been in a lane
or how long nothing happened to it.

## 2. Decision

- **One rule model.** A rule is `{when, action, name, enabled, params}`; `when` is the condition tree of ADR-052/060 (`rules/tree.py`),
  the fields and actions are described by `GET /api/rules/schemas` (purposes `lane` and `board`). The actions are a small registry
  (`ACTIONS`): `set_done` (lane only), `archive` (lane, board), `delete` (board only), `label` (`text` 1 to 24 characters, `tone`) and `colour`
  (`tone`, `mode` `fill` or `border`). Tones are the semantic ones green, red, yellow, blue, neutral, never a free colour. A new condition or
  action is one entry in the catalog and one in the registry.
- **The word *mark* (ADR-098):** on the page the action `label` is called *Add a mark* (the chip it draws is computed from the rules and stored nowhere); *label* means the stored labels of a card. The key `label` and `marks.labels` stay as they are in the API.
- **Conditions:** lane, state (a list of the ids of values of the card state, [ADR-097](097-card-state.md)), label (*has* or *has not*, a list of the ids of labels, [ADR-098](098-card-labels.md)), time in the lane, time since the last activity, age of the card, time since archived, title, text, has a parent,
  artifact fields (`field.<name>`). Durations are seconds in the API.
- **Time in the lane** comes from the history (`task_activity`): the newest entry of kind `lane` or `created` of the card. No new column and
  no backfill: the history is already there for every card. A card whose entries were pruned (more than 500 per card) falls back to its creation.
  **Last activity** is the newest of the card's activity, its comments and its last change (`updated_at`), except the sweeper's own entry
  `archived` and the archiving itself, which are no sign of life.
- **Marks are derived, not stored.** Every read of a card (`marks` on `GET /api/tasks`, one card, `/api/v1/artifacts`, the events) computes
  `{done, labels, colour}` from the rules and the facts of the moment. All cards are looked at in one pass: three grouped queries for the
  facts, however many cards there are (a test counts the statements for 60 cards). While no rule is on, nothing is queried.
- **Archive and delete change data** and are done by a sweeper: every `OPENARTIFACT_CARD_SWEEP_INTERVAL_SECONDS` (default 900, `0` only on
  saving) and at once when rules are saved or `POST /api/board/rules/sweep` is called. Archiving sets `tasks.archived_at` (migration 0058)
  and `tasks.archived_from_status` (the lane it was in) and writes the activity entry `archived`; the card's `updated_at` stays. A card with a
  running run is never archived (by hand: 409; by a rule: skipped).
- **The archive is the set of cards with `archived_at`.** `POST /api/tasks/{id}/archive` and `.../unarchive` (also `/api/v1/artifacts/{ref}/...`)
  do it by hand. *Unarchive* puts the card back into `archived_from_status` at the very top (smallest position minus one; the first lane when that
  lane is gone), clears both columns and writes the activity entry `unarchived`, from which the time in the lane counts again. A lane that holds
  archived cards cannot be deleted (they count as its cards). **An archived card is read-only on the server:** a change, a field, a comment (add,
  edit, delete), a move, a delete by the user and a run are 409 `archived`; only *unarchive* is allowed (and the delete of a board rule). Archiving a
  parent archives only that card: its children stay on the board and keep their parent link to the archived card.
- **Lists:** `GET /api/tasks?archived=exclude|include|only` (default `exclude`: the board), `sort=archived_at|title`, `order=asc|desc`
  (`only` defaults to newest archived first), `limit` (1 to 500) and `offset`, header `X-Total-Count` (same for `/api/v1/artifacts`); the MCP
  tool `list_artifacts` takes `include_archived`. One card by id or number, its comments and its history stay readable. A card carries
  `archived_at`, `archived_from_status` and `archived_from_lane` (that lane's title now, `null` if gone).
- **Delete is the dangerous action** and is fenced: only for the board; only for cards that are already archived (so *archive* and
  *delete* are two steps with a wait between); it needs a condition and a `delete` rule is **off until switched on**; a card with children
  or with a running run is never deleted (they are *spared*, and the preview says why); the deletion goes through `ArtifactService.delete` (the
  same path as a delete by hand, which publishes `task.deleted`); every deletion is logged (the last 100 under `GET /api/board/rules/deletions`
  and the application log); `POST /api/board/rules/preview` and `POST /api/board/rules/sweep?dry_run=true` say what *would* happen.
- **Conflicts:** `set_done` and `archive` hold when any rule holds; labels add up (the same text and tone once); the first matching colour
  wins, the rules of the card's lane before those of the board, each in the order of its list.
- **A rule without a condition holds for every card of its place.** This differs on purpose from the retention rules, where a rule without a
  condition does nothing: a lane that looked finished is the rule *Set card as done* without a condition. `delete` refuses it.
- **Storage:** one row `cards.rules` in `app_settings` (`{"lanes": {key: [rule]}, "board": [rule]}`, at most 20 rules per place); a stored
  rule that no longer fits makes the whole row count as empty, rather than act on a guess.
- **The lane style follows the rules:** `PUT /api/lanes/{status}` with `style` adds or removes the unconditional `set_done` rule, and
  saving the rules sets `style` to `finished` while that rule is there, so the old API and the new one agree. Migration 0058 turns every lane
  with the style `finished` into that rule.
- **API:** `GET/PUT /api/lanes/{status}/rules`, `GET/PUT /api/board/rules`, previews, sweep, deletion log; events `cards.rules.changed`,
  `board.updated` (`{archived, deleted}`), `board.resync`, `board.lanes`.

## 3. Consequences

- The board page (card #119) draws `marks`: strikethrough for `done`, chips for labels, fill or border for the colour, and a *Show hidden
  cards* switch for `include_archived`; the lane menu and the board menu get the rule list like the retention window.
- A colour that depends on time changes while nobody saves anything: the page asks again when it reads (the list is read on load and on
  `board.resync`), there is no push at the moment a threshold is passed.
- Time in the lane is as good as the history: cards moved before the history existed (ADR-058) count from their creation.
- Delete cannot be undone; the safeguards above are the only protection, so the owner has to switch it on.

## Addendum 1 (2026-11-26): the rules editor (card #119)

- **One window for both places.** `card-rules-modal` (`tasks/card-rules-dialog.js`) replaces the old lane settings window. It has the frame
  of the retention rules: the rule list (switch, sentence, chevron, bin, *Add rule*) and, after a click, one rule with *If* (rule builder)
  and *Then* (the action with its settings). The lane menu's *Settings* opens it for the lane (title `Lane settings`, the lane as a chip),
  the board menu gets a new *Settings* entry for the board's rules (title `Board settings`). The components are the shared ones
  (`RuleList`, `RuleEditor`, `RuleBuilder`); the editor learned the settings of an action (`schema.actions[].params`, `defaults`,
  `startsOff`) and the list keeps a rule's `params`.
- **The schema comes from the server** (`GET /api/rules/schemas/lane|board`); `tasks/card-rules-schema.js` adds the texts and, for the
  board, the lanes as the choices of the field *Lane* (a list value, which the server's `is` accepts). *Set card as done* exists for a lane
  only; the board offers archive, delete, label and colour.
- **The preview is the card itself.** `tasks/card-sample.js` copies the board's card template and `card-marks.js` draws on it what the rule
  would do (strikethrough and dimming, label chip, colour as fill or border, a dashed outline for archive). It is shown beside the open
  rule, and in a small window while a rule of the list is hovered or focused, with the number of cards the rule touches now
  (`POST …/rules/preview`, asked once per rule).
- **Marks replace `lanes.style` in the browser.** The board's cards and the card dialog (title, label chips, colour frame) draw the
  server's `marks`; the CSS of `.lane--finished` is gone (the server still sends `style` for the old API). The board reloads on
  `cards.rules.changed`, `board.updated` and `board.resync`.
- **A rule that deletes** starts switched off, must name at least one condition, and asks before it is saved on: Save shows how many
  archived cards it would delete, and only a second click on *Save and delete* saves. The board's window also has *Preview now* (a dry run
  of the pass: `POST /api/board/rules/sweep?dry_run=true`) and the log of what rules deleted.
- The old `LaneSettingsDialog` (the switch "Cards look finished") was removed; the rules window replaces it.

## Addendum 2: the archive in the board page

The archive has a view on the board page (`tasks/archive-view.js`, built on `ManagementPage` with the new option `readOnly`: no pencil, no bin).

- **Entry:** the board's menu (the "more" button next to *Add lane*) has one entry whose text changes: *Show archive* / *Hide archive*. The view
  takes the place of the lanes; *Add lane* is hidden while it is shown. It reads `GET /api/tasks?archived=only&sort=archived_at&order=desc&limit=500`
  and follows `board.updated`, `task.updated` and `task.deleted`.
- **Tiles and panel:** two thirds tiles, one third panel. Order: the time of entry into the archive (newest first by default; oldest first,
  A–Z and Z–A can be chosen). Panel tabs: *Details* (text, archived and created time), *Comments*, *History*, *Context* (the lane the card came
  from, the parent, the artifact fields that are set; pipeline, stage and action are left out). Everything is read only.
- **The one change:** *Remove from archive* (Details tab) calls `POST /api/tasks/{id}/unarchive`; the card goes on top of the lane it came from.
- **By hand:** the rail of the artifact dialog has an *Archive* action (above *Delete*) that calls `POST /api/tasks/{id}/archive`. Events of an
  archived card (`task.updated` with `archived_at`) take it off the board and close its open dialog.
- **History:** the entries `archived` and `unarchived` read "moved it to the archive" and "took it out of the archive, back to {lane}".

## Addendum 3 (2026-11-26): a rule can be "always"

The server already treats a rule without a condition as *holds for every card of its place* and derives the marks at every read, so a
card that leaves the lane loses the state at once. What was missing was saying so in the editor (*If all of these* with *No conditions
yet* looked unfinished). No data change, no migration.

- **The choice.** In the rules window of a lane and of the board, a rule has *Always (every card in this lane)* / *(every card on the
  board)* or *Only when…* above its conditions. *Always* hides the condition tree; *Only when…* shows it. A new rule starts as *Always*;
  going back to *Always* clears the tree. There is no *always false*: a rule that never holds is a rule that is switched off.
- **Stored as before.** An empty `when` group is *always*. The choice is a flag of the open window (`rule.conditional`, dropped by
  `kept()`, never saved); a rule that has conditions reads as *only when*. *Only when…* with no condition yet keeps Save off, because
  it would be saved as *always*.
- **A rule that deletes** needs a condition (as before, the server refuses it): *Always* is disabled for it, and choosing the action
  switches the rule to *Only when…*.
- **The list** tells a rule without a condition as *Always: Set card as done*.
- **Opt-in.** The shared `RuleEditor` and `rule-list-model` offer the choice only for a schema with `always` (`buildSchema(…, {scope})`
  of the card rules). The retention rules and the guards keep their meaning: an empty rule does nothing.
- Design: [2026-11-26-optional-rule-condition-design.md](../../superpowers/specs/2026-11-26-optional-rule-condition-design.md).

## Addendum 4 (2026-11-26): an archived card in the dialog of the board, read only

- **"Show more"** of the text in the archive panel (Details tab) no longer unfolds the text in the narrow panel: it opens the card in the
  same `ArtifactDialog` a card of the board opens in (`ClampedText` got the opt-in option `onMore`; `ArchiveView` has `onOpen`, `main.js`
  `showArchived`). The panel keeps its own *Remove from archive* button.
- **Read only is a mode of that window, not a copy** (`openView(…, { readOnly: true })`, off for every other opening). It hides what writes:
  Edit, Run, the comment box with its Send and the menus of the comments (`[data-readonly]` in `task-dialog.css`), and switches off the rail's
  Lane, Parent, Status ([ADR-097](097-card-state.md)), Pipeline, Stage and Action and the artifact fields; the lane chip under the title is switched off too. Tabs, the references in
  the text and the history stay as they are. The server's 409 `archived` stays the rule behind it.
- **The rail:** Archive and Delete are gone; *Remove from archive* (`nav.unarchive`, registered in `web/navigation.py` after Delete) takes
  the place of Delete, the last entry. Archive keeps its row as an invisible gap, so no other entry moves. It calls the same
  `POST /api/tasks/{id}/unarchive` as the panel (`ArchiveView.restore`), closes the window and takes the tile out of the archive.
- **Events:** the event that archives a card closes its dialog on the board, but not the read-only one (that is where it is looked at); the
  read-only window closes when the card leaves the archive elsewhere or is deleted.

## Addendum 5 (2026-11-28): a colour of one's own and the Format action

- **Custom colours (the owner's decision).** The five tones were not enough. *Colour the card* takes the tone `custom` with `params.hex`; the rule's
  mark is `colour: {tone: "custom", hex, mode}`. **HEX** (`#RGB` or `#RRGGBB`, the `#` optional) is the notation because it is what people copy from
  a design tool or a brand guide, it is one short text, and the browser's colour picker speaks it. The server writes it as upper-case `#RRGGBB`
  (`normalise_hex`) and refuses anything else with the reason *a colour is written as #RGB or #RRGGBB*; the dialog keeps *Save* off with the same
  words while the field is not a colour. No other notation (names, `rgb()`, alpha) is taken. The fill stays a soft tint (`color-mix`, 18%) of the
  colour, so the card's text stays the theme's and readable whatever colour is chosen; a *text* colour gets a hint with the contrast ratio when it
  falls under 4.5:1 on the surface it stands on. The field is the shared component `components/colour-field.js` (with `colour-model.js`: parsing and
  the WCAG contrast), used by *Colour the card* and by *Format*.
- **Format replaces *Set card as done* for new rules.** A new lane rule offers *Format the card* (the board's rules offer it too). `params` has a `title`
  and a `body` part, each with a colour (`tone`, or `custom` with `hex`; left out = unchanged) and the effects `bold`, `italic`, `strikethrough`,
  `underline` (only the ones that are on are stored); at least one setting is needed (422 otherwise). The mark is `marks.format: {title, body}`; the
  first matching format rule wins, as the first colour does. A card on the board draws the title and the text apart; the dialog's title follows; the
  Grouped view's rows stay as they are.
- **How "done" is expressed now.** *Format* with *Strikethrough* on the title and a grey text colour does what *Set card as done* did. The old action
  is not removed: a stored `set_done` rule keeps its mark `done`, the lane style `finished` still follows the unconditional `set_done` rule (the
  `style` of the lane API is unchanged), and the rule editor shows the action on the rule that has it (`legacy` in the schema of
  `GET /api/rules/schemas`), but never offers it for a new rule.
- **Out of scope.** Colouring a part of the text (inline Markdown colour) is not part of this; it could come later as a Markdown extension.
- **The settings of *Format* are built from the dialog's own parts (2026-11-28, UI cleaned).** Each part is a section of the form view (`.fv-section` with its legend) and the two sections *Title* and *Body* stand one under the other (the part is called *Body* in the UI; the stored key was `body` already). The colour of a part is the same choice row as the tone of *Colour the card* (`#choiceRow` of `rule-editor.js`: the label above the select, `.rs-rule__param`, the same width), the custom colour is the shared `ColourField` (its label takes the label class of the window it sits in: `labelClass`), the four effects are the shared `Checkbox` (size `md`) in a row of the dialog's settings. The first version had its own boxes, its own grid and an own label look; that CSS is gone.

## Addendum 6 (2026-11-28): three actions of a lane (card #185, [ADR-109](109-lane-meaning-and-progress-of-a-parent.md))

- A lane's rules also offer `phase` *Lane meaning* (Backlog, In Progress, Done), `set_state` *Set the state* and `add_labels` *Put labels on the card* (not the board's rules).
  `phase` is derived like the other marks (`marks.phase`, `phase` on the card, `meaning` on the lane); `set_state` and `add_labels` are **stored changes made when a card enters the lane**,
  with a history entry of the actor *Lane rule*. `params` are ids of states and labels; a state or label that a lane rule names cannot be deleted and the rule is refused (422) when
  it names one that does not exist. `marks.done` (*Set card as done*, drawn struck through) keeps its meaning and is not the phase.

**Addendum 7 (2026-11-28): the field *Phase of the lane*.** A condition of a lane or board rule can test `phase` (`backlog`, `in_progress`, `done`): the meaning of the card's lane (ADR-109 addendum 2).

## Addendum 8 (2026-11-30): several actions in one rule, *Labels*, *Remove a mark*, and a rule that no longer fits

**Several actions.** A rule is `when` plus a list `actions: [{action, params}]` (1 to **6**; more is 422), `name` and `enabled`. All actions run from the same `when`: the derived marks (format,
colour, mark, phase, set as done) and the sweeper's `archive` / `delete` behave as before, once per action; the stored changes (`set_state`, `labels`, ADR-109) run **once when the card enters the
lane, in the order of the list** (the first holding `set_state` of the lane still wins). Each of `set_state`, `phase`, `colour`, `format`, `archive`, `delete`, `labels` (and the old `set_done`)
may appear **once** in a rule, because two of them would contradict each other: a duplicate is 422 with `a rule can have the action X only once`; `label` and `unmark` may be repeated. A rule with a
`delete` action is off until switched on and needs a condition, as before; every action must be one the place offers. **Compatibility, no migration:** the rules stay JSON in `app_settings`
(`cards.rules`); on load the old shape (`action` + `params` beside `when`) is read as `actions: [that one]` and only the new shape is written and answered. The API still **accepts the old shape**
(`PUT /api/lanes/{lane}/rules`, `/api/board/rules`, the previews). The marks derivation, the sweeper, the checks that keep a used state or label from being deleted and the editor's previews read
`actions`. Retention and guards share the editor component but keep exactly one *Then* (the editor option `multipleActions`, off unless the schema says so: the card rules' schema does).

**The editor.** The *Then* block is a list of rows: the choice of the action with its settings, the shared up/down arrows (`move-buttons.js`) and a bin; a *+ Then* button adds a row (hidden at six); an
action that may appear once is not offered in the other rows. The rule list reads *Set the state: Closed; Labels: + Shipped, − Bug, all others stay, when …* (every action in turn, then the condition).
The choice *Always / Only when…* is unchanged.

**`labels` replaces `add_labels`:** see ADR-109 addendum 3 (the matrix *Add / Remove / Keep* per label and *All other labels*; the editor shows a row per defined label with the shared `RadioGroup`; Save
is refused with `cards_rules.labels_no_effect` while the action changes nothing).

**`unmark` *Remove a mark* (lane and board).** `params: {"text": "<mark text>"}` (1 to 24 characters). While its condition holds for a card, every mark of that card whose text equals it (trimmed,
case-insensitive) is not drawn; **taking off wins over giving, whatever the order of the rules**, so a lane rule can hide a mark that a board rule gives. The text field of the editor is the shared
`Combobox` (free text) with the mark texts that the other rules of the lane and the board give as its pick list. There is no "update" mode: replacing a mark is *Remove a mark* and *Add a mark* in one rule.

**A broken rule disables only itself.** `load_rules` used to drop the whole stored rule set when one rule failed validation (one unknown action removed every rule of a lane). Now each rule is
validated alone: one that no longer fits is skipped (a warning in the log, once per problem) and the others stay active. The skipped rule is **not shown in the editor and is gone after the next
save of its list** (a listing of unreadable rules with a problem text in the editor was not built; open point).

## Addendum 9 (2026-12-02, card #369): the action *Move card to lane*

**The action.** `move` (*Move card to lane*, lane and board rules) with `params: {"lane_id": "<lane id>"}`; a title is accepted and stored as the lane's id (ADR-090). It may appear **once** in a rule. When
the rules are saved a lane that does not exist is 422 (`Unknown lane '…'`), and a **lane's** rule that names **its own lane** is 422; a board rule may name any lane. A rule whose lane is deleted later "no longer
fits" (addendum 8) and does nothing. Done lanes are targets like any other (ADR-111 addendum: the rule is a source the user fixed). No migration: the rules stay JSON in `cards.rules`.

**When it is looked at.** The owner's decision A (no new triggers): after **every saved change of a card**, which is a change by `PATCH`/the MCP tools/the Artifact node (a label, the state, a lane entered, a title, ...), the
creation of a card and the taking of a card out of the archive. Nothing is looked at when nothing was saved, and **the existing cards are not touched when a rule is made** (decision D: take the label off and put it back).
The condition of the rule (*Always* or *When ...* with any of the criteria) decides. `move_artifacts` and the other tools go through the same service call, so they trigger it as well. A condition on time
(*Time in the lane*) is only read at such a moment: nothing moves a card because time passed.

**Which rule.** The rules of the card's **lane before the rules of the board**, each in the order of its list; the **first rule that is on and holds** wins (a rule whose lane is gone is passed over), one move per trigger.
After the move the card is a card that entered a lane: the **entry rules** of the target lane run (ADR-109) and the move rules are looked at again for the card in its new lane, in the same *chain*. A board rule that names the
lane the card is in holds, wins and leaves the card where it is.

**Who moved it.** The move is the ordinary change of the lane (events `task.updated`/`task.moved`, `activity.created`, the parent's progress ADR-109): the history names the actor `system` / *card rule* and the entry
`lane` carries `rule: {place, lane, lane_id, index, name, key}` (names at the time; `key` is a short fingerprint of the rule's condition and actions, so the loop guard finds the same rule again unless it was edited).
The answer of the change that triggered it shows the card where it ended up.

**A move that is not made is written down**: the activity entry `rule_move_skipped` (actor *card rule*, `data.reason`, `from`, `to`, `rule`) for `processing` (a run works on the card, ADR-111: the lock is respected, also
for the run's own changes in this first version), `archived` (a change and the archiving in one request), `cycle`, `loop` and `refused` (the move itself was refused, e.g. the lane was deleted meanwhile). Nothing is made up
later. The entry is the whole of the notice: no event other than `activity.created`.

**Loop guard, two layers.**
1. **One chain**: the lanes a chain has been in (the lane the card came from, the lane it is in, every lane the rules moved it to) are kept in memory; a move into one of them is not made (`cycle`). Every new trigger is
   a new chain, so a card that rules move Review, In Progress, Review over a week is no loop (the tests move it eight times, a day apart).
2. **Over chains**: `LOOP_MOVES` = **5** moves of one card by rules within `LOOP_WINDOW_SECONDS` = **30** seconds with **no person in between** are a loop. The moves are read from the card's own activity (they are the `lane`
   entries of the actor *card rule*: who triggered each move is stored with the move, nothing is kept in memory); a person is a `user` (the browser) or the `assistant`, any entry of whom ends the run, while a script (`api`,
   `mcp`), a run or the system does not. The numbers: a person needs clearly more than half a minute for five moves of one card, a computer does a loop in well under a second. When the fifth move is made (or
   a rule wants a sixth in the window), further moves of the card by rules stop, the rules that made the moves are **switched off** (`enabled: false` and `disabled_reason: "loop"`), a `rule_move_skipped` entry with reason
   `loop` names them and **the finding `rule_loop`** is raised (ADR-106 addendum 5). The state *off* already existed (`Rule.enabled`); only the reason is new. The user switches the rule on again by hand (the reason goes).
   The loop guard is not run by anyone but the rules: five moves by people, even within seconds, switch nothing off.

**Editor.** *Move card to lane* is in the list *Then* with a choice of lanes (the shared choice row; a lane's rule is not offered its own lane); a rule that is off because of the loop guard shows **Off** with the reason
beneath its summary, and the switch of the row turns it on. A rule whose lane is gone reads "The lane of this rule is not there any more" and cannot be saved. There are no new triggers in the editor.

**Open points (not built):** the later question whether a rule may move a card on behalf of a run that works on it (the lock holds for now: `processing` is skipped); a notice in the History that is more than one line per skipped move;
a retry of a skipped move when the run ends. The activity `kind` column is declared `String(16)` and `rule_move_skipped` has 17 characters: SQLite does not enforce the length (the database is SQLite only); the declaration was not
widened because the card expects no migration.

## Addendum (2026-12-06): the action *Notify*

A lane or board rule may have the action `notify` ([ADR-145](145-the-action-notify-tells-that-a-rule-was-executed.md)): no settings, once per rule, and only together with an action that is carried out on a card at a moment (`archive`, `delete`, `move`, `set_state`, `labels`: `card_rules.ACTING`); the marks are derived and have no moment of execution. Each card the rule is executed on gets one success notification that names the rule and leads to the card (the board for a deleted one).
