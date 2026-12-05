# ADR-090: A lane has an id and a name; the key it was made from says nothing

**Status:** Accepted  
**Date:** 2026-11-27  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-011](011-board-interactions-sse-and-pointer-dnd.md) (lanes are rows; the key stays the storage value), [ADR-036](036-ui-conventions-and-lane-settings.md) (MCP `list_lanes`)  
**Amended by:** [ADR-092](092-reorder-the-lanes.md), [ADR-097](097-card-state.md), [ADR-098](098-card-labels.md)  
**Implemented in:** migration 0069 (`lanes.uuid`), `tasks/lanes.py` (`pick_lane`, `resolve_lane`, `require_lane`), `tasks/service.py` (`lane`, `lane_name`/`lane_id` on a card), `api/board_tools.py` (the board tools of MCP), `tasks/schemas.py`  
**Affected chapters:** guides [API reference](../../guides/api-reference.md), [integration](../../guides/integration.md)

## 1. Context

Lanes are the owner's: they are added, renamed and deleted freely. A lane's `key` (the value `tasks.status` holds) is made once from the first title
(`Code Review` becomes `code_review`) and never changes. On the owner's board the lane made as `in_progress` is now called *Must have*, `done` is *MVP*,
a lane called *DONE* got the key `done_2`, `backlog` is *Optional*: **the keys no longer mean what they say.**

The MCP tools spoke in keys. `list_lanes` showed `status` (`in_progress`) and `key` (`in-progress`, the form the web page uses), the cards showed
`lane: done`, the filters compared `status == lane` and an unknown value gave an **empty answer**. An agent that listed the lanes took the `key`, got
0 cards for *Must have* (the board holds 40) and for *DONE*, reported them as empty, and read `done` as "finished" although it is the owner's *MVP* lane.
That is not a mistake of the agent: the interface gave it a name that lies and then answered a wrong question with silence.

## 2. Decision

- **A lane has an id and a name.** The **id** is a uuid (`lanes.uuid`, unique): it never changes, says nothing and survives a rename. The **name** is
  the title the user typed (unique ignoring case, changeable). Interfaces for people and agents address a lane by its name or its id.
- **The key stays storage.** `tasks.status` keeps the key, so nothing is migrated and the web page works as before. The key appears in no interface for
  agents (MCP). In REST it stays where it was (`status` of a card and of a lane, the path of `/api/lanes/{status}`) because the web page and existing
  scripts use it; REST gains `id` on a lane and `lane_id` and `lane_name` on a card, additively.
- **One resolver** (`resolve_lane` in `tasks/lanes.py`) turns what a caller gives into a lane. A value that fits more than one lane is taken in this
  order (corrected 2026-11-27, see addendum 1): a **title exactly as typed**, the **old key** exactly as stored, the **id**, a **title with trimming and case
  ignored**. An unknown value is an error that lists the lanes **by name**:
  `Unknown lane 'in-progress'. Lanes: Optional, Must have, MVP, DONE, Platform` (422 in REST, an error text in MCP), never an empty answer.
  *(Superseded by addendum 2: the old key is no input any more.)*
- **MCP speaks names and ids.** `list_lanes` answers `name`, `id`, `style`, `artifact_count`, `position`, `deletable` (no `status`, no `key`, no `hue`). A card
  record (`list_artifacts` brief and full, `get_artifact`, `create_artifact`, `update_artifact`) has `lane` (the **name**) and `lane_id`; the storage
  key (`status`, `archived_from_status`) is not shown. `list_artifacts`, `count_artifacts`, `search_artifacts`, `create_artifact`, `update_artifact` and
  `move_artifacts` take a lane by name or id (`lane`); `count_artifacts` answers the lane's name.
- **Where a lane is named in REST** (a card's `status` on create and update, the lane in `/api/lanes/{status}`, `/api/lanes/{status}/rules`, the
  preview of a rule) the same resolver is used: a name, an id or a key.
- **The web page never shows an id.** A lane is drawn by its title; the id is for interfaces.
- **Audit: nothing in the application reads a lane's meaning from its key.** The key is an identity only: the foreign key of `tasks.status`, the key of the
  card rules table, the lane of an archived card (`archived_from_status`), the first lane by position (the default of a new card and the home of a hidden
  card), the `finished` look by the `style` column. The one place that still names lanes by key is the guards' view (`v_guard_lanes`, `v_guard_artifacts.lane`
  and the facts `lane.<key>`): it is an interface written by the user, not by an agent, and stays as it is until the guards get their own decision (decided in addendum 3: the guards name a lane by its id).

## 3. Consequences

- An agent that renames nothing gets the same cards as the owner sees. A lane renamed at noon is found by its new name at once.
- A typo in a lane name is a clear error with the names to choose from, in every tool.
- A card in a REST answer says two things about its lane, the storage key (`status`, for the page) and the lane (`lane_name`, `lane_id`).
- An MCP client that read `status` from a card or `list_lanes` gets `lane` and `name` now; the old key still works as an input.

## 4. Not in this decision

Changing the web page's `data-lane` (the key stays its DOM address), making the guards address lanes by name or id, and removing the key from REST.

## Addendum 1: a key is not a lookalike title (2026-11-27)

The first order put a title (case ignored) before the old key. The board's lanes are `Optional` (key `backlog`), `Must have`, `MVP` (key `done`) and `DONE`
(key `done_2`): the web page sends the key of the lane a card is dropped on, so dropping a card on *MVP* sent `done`, which matched the **title** *DONE* and the
card landed in the wrong lane. Now an exact title wins, then an exact key, then the id, then a title with another case: `done` (as the page sends it) is MVP,
`DONE` (as typed) is the lane titled DONE, `must have` still finds *Must have*. A test covers it (`test_a_key_the_web_page_sends_is_not_taken_for_another_lanes_title`).

## Addendum 2: the old key is no input any more (2026-12-01, card #263, stage 1)

On 2026-12-01 cards landed in the lane titled *MVP* because they were sent with `status: "done"`: that lane was made as `done`, and the resolver took
the old key before a title in another case. The key says nothing after a rename, so it cannot be an input at all. Decisions of this stage (the
storage is untouched; replacing the key as the foreign key of `tasks.status` is stage 2 of card #263 and not built):

- **The resolver takes the id, the title exactly as typed, then the title with trimming and case ignored.** The old key is an unknown value like any
  other: 422 in REST and an error text in MCP, `Unknown lane 'done'. Lanes: Optional, Must have, MVP`. A value that fits more than one lane
  (possible only if the unique index on the titles were broken) is refused too (`fits several lanes`), never guessed. This holds everywhere the
  resolver is used: a card's `status` on create and update, the lane in `/api/lanes/{lane}`, `/rules` and `/rules/preview`, `POST /api/lanes/order`,
  the lane in the sort and the lane-header sets, and every MCP tool with a `lane`.
- **The responses stop showing the key.** `LaneRead` has no `key` and its `status` is excluded from the answer (the attribute stays for the code, it is not
  serialised); the web page's `data-lane` is the lane's **id** (the add button has `data-lane-id`), the page takes cards to their lane by `lane_id`.
  A card keeps `status` in its answer: **it is internal, the storage key, not an input** and not what a client should read (use `lane_id` and
  `lane_name`); removing it would change hundreds of reads in the tests and clients for no gain before stage 2, which replaces the column. A card
  also carries `archived_from_lane_id` (the id of the lane it was archived from; `archived_from_status` is internal like `status`).
- **The card rules' condition `Lane is …` names the lane by its id** (as *State is* names a state by its id). Saving a board rule resolves a name to the
  id (an unknown lane is 422 with the names); a rule stored before holds the key and is read as the id of that lane, so no stored rule stops
  working. The fact `lane` is the lane's id.
- **The artifact node's output `lane` is the lane's name**, not the key.
- **The web page never shows an id as text**; it uses it as the address of a lane in the DOM (`data-lane`, element ids) and in requests.
- *Not built in stage 1:* the storage; stage 2 is addendum 3 (the key becomes the id instead of a new column `lane_id`).

## Addendum 3: the key is the id (2026-12-01, card #263, stage 2)

The key was a relic that only the storage still needed: the foreign key of `tasks.status`, the key of the card rules, the lane of an archived card and the
facts `lane.<key>` of the guards. Replacing it by a new column `lane_id` would rebuild `tasks`, which the guard views forbid (every migration since 0066 drops
them first), and it would give a second name to the same thing. So the storage keeps its column and **changes what it holds**:

- **`lanes.key` holds the lane's uuid** (migration 0096: `lanes.key := lanes.uuid`). `tasks.status` and `tasks.archived_from_status` hold that id; so does
  every other copy of the key, rewritten in the same migration: the rules per lane and the values of the condition `Lane is …` in the card rules
  (`app_settings` `cards.rules`; a key becomes the id, an id stays), the log of deleted cards (the lane as its name), and the facts `lane.<key>` in the
  conditions of the guards (`guard_definitions.condition` and `guard_versions.content`, with the `fingerprint` recomputed so a draft and its published
  version stay equal). Only `UPDATE`s: no table is rebuilt, the guard views stay. A check at the end of the migration fails it if a card lost its lane.
  `lanes.uuid` stays as the same text (a second column for the same value; it goes the day `lanes` is rebuilt for another reason). The column is still
  declared `String(32)`: SQLite does not enforce the length.
- **A new lane gets a new uuid as its key**, no slug of the title (`key_for` is gone).
- **The downgrade does not change the data.** The old keys are not kept (a column of them would be what the migration removes), so the three first lanes get
  no slug back; the older code works with keys that are uuids. The frozen snapshots of past executions keep the guard's old `lane.<key>`: they are history.
- **The guards name a lane by its id and show its title.** The fact is `lane.<id>`. The rule builder of the guard editor offers the board's lanes **by
  title** and stores the id; a rename does not break the guard. Saving a guard through the API turns a title (or an id) after `lane.` into the id; a lane that is
  not there is 422 with the names of the lanes. The condition text of a handover question says the title. Every lane has a fact now (0 when it is empty), so
  `lane.<id> equals 0` can hold. A guard's action gets the fact as the variable `guard_lane_<id>` (hyphens become `_`).
- **The views of the SQLite node:** `v_guard_lanes` is `id`, `title`, `position`; `v_guard_artifacts.lane` is the lane's id and `lane_title` is its title.
- **No shim:** the card rules no longer read a key as an id on load; the stored values were rewritten by the migration. `LaneRead.status` and a card's `status`
  are the same text as the lane's `id` (not an input, as before).
- A list of the board (`GET /api/tasks`) is ordered by the lane's position, then the card (it was ordered by the key's text).
