# ADR-126: The change log of pipelines, actions, guards and agents: the core (table, recorder, read route, event)

**Status:** Accepted  
**Date:** 2026-12-01  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-084](084-data-storage.md) (a table that the user can see, removed only by its cap), [ADR-055](055-comments-on-artifacts.md) (the author kind `assistant`)  
**Amended by:** Addendum 1 (the writing sites, card #254)  
**Implemented in:** migration `0093_definition_changes`; `models/changes.py` (`DefinitionChange`), `changes/recorder.py` (`record`, `announce`, `clean`), `changes/service.py`, `changes/schemas.py`, `api/changes.py` (`add_changes_route`) and its use in `api/graphs.py`, `api/guards.py`, `api/agents.py`, `comments/schemas.py` (`assistant`), `engine/storage.py` (`definition_changes`)  
**Affected chapters:** guides [API reference](../../guides/api-reference.md); arc42 [9](../arc42/09-architecture-decisions.md)

Card #253, the first of the assistant cards (#175). Nothing in the application records yet; the sites that change a definition are card #254, the open editor that listens is card #255.

## 1. Context

A card has an activity ([ADR-058](058-activity-log-of-artifacts.md)): who changed what and when. A pipeline, an action, a guard and an agent have only the versions that were published (`graph_versions`, `guard_versions`, `agent_versions`). The draft is not a row of its own or is replaced as a whole, and nobody is named for a change of it. The assistant (card #175) will change drafts, so the owner wants to see who did what, the assistant included. `task_activity` cannot hold this: its `task_id` belongs to a card and its `kind` has 16 characters.

## 2. Decision

### 2.1 One table for the four kinds of object

`definition_changes` (migration 0093, `CREATE TABLE` only): `id`, `object_type` (`pipeline`, `action`, `guard`, `agent`), `object_id`, `kind` (up to 32 characters, chosen by the writer, not a fixed list: card #254 names its kinds), `actor_kind`, `actor_name`, `data` (JSON text), `created_at`; the index `(object_type, object_id, created_at)`. A pipeline and an action are both rows of `graphs`, but they are kept apart so the entry says what it is.

### 2.2 Names, never values

`data` holds the names of nodes and fields (and counts). `changes.recorder.clean` enforces it for every writer: a text is cut to 80 characters (`short()` of the activity), a list to 50 items, nesting to 3 levels (deeper only the key names remain), and the value under a key whose name says secret, password, token, api key, authorization, credential or private key is replaced by `***`. A secret can still not be recognised under an innocent name, so a caller passes names and not values; `clean` is the net under that rule.

### 2.3 The cap and the deleted object

At most **500 entries per object**; the oldest go when a new one is written (same as the activity). There is **no foreign key** to the object, so the entries of a deleted object are **kept**: the log says what happened to it, and `GET .../{id}/changes` answers an id that no longer names an object but still has entries. An id that never had any is a 404. Under [ADR-084](084-data-storage.md) the table is **visible** (a user can read it through the API), so the cleaning pass never touches it; the cap is the only rule that removes entries, like for `task_activity`. Entries of an object that is gone stay until the cap or a later owner's rule (a setting of days) removes them; none exists yet.

### 2.4 The recorder

`changes.recorder.record(session, object_type, object_id, kind, actor, data=None)` has the shape of `activity.recorder.record`: it writes in the caller's transaction (flush, no commit), prunes the cap and returns the entry. An unknown object type or a kind of 0 or more than 32 characters is a `ValueError`. After its commit the caller calls `announce(bus, entry)`.

### 2.5 The author kind `assistant`

`Author` gets the kind `assistant` (`comments/schemas.py`, `AUTHOR_KINDS`). No database constraint listed the kinds (the columns are plain strings), so no table changes.

### 2.6 The read route

`GET /api/pipelines/{graph_id}/changes`, `/api/actions/{graph_id}/changes`, `/api/guards/{guard_id}/changes` and `/api/agents/{ref}/changes` (an agent by id or name) answer `{items, next}`: newest first, `limit` 1 to 200 (default 50), `before` the cursor of the previous page (the cursor of the activity). They are in the editor's routers, so they have the same gating as the routes beside them (the API token or the browser session). They are **not** under `/api/v1`: reading them there is a decision for later (the assistant is only reachable from the front end, card #175).

### 2.7 The event

`definition.changed` (`{object_type, object_id, kind, actor_kind, actor_name}`, never `data`), published by `announce` after the commit. The Changes tab listens to it (card #267, see the addendum); the open editor's handling is card #255.

## 3. Consequences

- The table is empty until card #254 hooks the writing sites (Addendum 1); the route answers empty pages for every existing object.
- No cascade on the object: deleting a pipeline leaves its entries, a few kilobytes at most per object (500 short rows).
- A later card may add a user setting that removes the entries of deleted objects after N days (ADR-084: the user sets it).

## Addendum (2026-12-01, card #267): the Changes tab

The display of the log, next to **Versions** in the detail panel of the four management pages (pipelines and actions in `editor/list.js`, guards in `guards/library-page.js`, agents in `agents/list-page.js`). The graph editor itself and the agent editor page have no versions area of their own, so they get no tab.

- **Pure model** `static/js/changes/changes-model.js`: `sentenceOf`, `actorName`, `markerOf`, `withFresh`, `routeOf`, `concerns`. A kind is a free word: the known ones (`created`, `renamed`, `draft`, `node_added`, `node_changed`, `node_removed`, `edge_added`, `edge_removed`, `published`) have a sentence (`changes.sentence.<kind>`, and `<kind>_names` when `data` holds names), any other reads as `<kind>: <names>` from the texts in `data` (counts and hidden `***` values are not names). `actorName` imports the generic `actorName` of `tasks/activity-model.js`; only the actor kind `assistant` is new (its own name and the icon `agent`). The card's History (`activity-model.js`, `activity-rows.js`, `history-tab.js`, its template and tests) is unchanged.
- **View** `static/js/changes/changes-view.js`: the rows are built with the classes of the card's timeline (`history-list`, `history-event`, `history-marker`) and nothing of a card (no comment jump, no executions); pages by the `before` cursor ("Load older"); an empty state; the data comes only from the read route. The one new rule in `history.css` puts the time under the sentence, because the detail panel is narrow.
- **Event:** `definition.changed` is in `EVENT_TYPES` of `static/js/tasks/events.js` and no longer in `SERVER_ONLY` (the tab handles it, `tests/test_event_contract.py` checks that the name is published and listened to). The tab reads the first page again only for an event of its own `object_type` and `object_id`, and keeps the older pages it has loaded; the tab ends its listener when its panel body has left the page.
- Not built: a grouping by day (the card's History has none either), the agent editor page, a tab inside the graph editor canvas.

## Addendum 1 (2026-12-01): the writing sites (card #254)

The sites that change a definition now write the log. Only the writing: the tab "Changes" that shows it is card #267, the browser's handling of the event card #255.

- **One entry per real change.** A call that changes nothing (the same name, the same setting, the same edge style, a draft equal to the saved one, switching an attachment to the state it has) writes nothing. Moving or resizing a node is layout and not logged; it would fill the 500 entries of a graph while someone drags.
- **Author.** `author_of(channel)`: a call with a token is `api` (an MCP tool `mcp`), the browser without a token is `user` ("You"). The assistant author is set later by the assistant's own tools through the same `changes.record`.
- **Same transaction, event after the commit.** The entry is written with the change (`changes/sites.py`: `record_for` for one entry, `Entries` for a service that collects them), and `definition.changed` goes out after the commit. A refused change (422, 409) writes no entry and no event. A service called without an author (not a request) writes nothing.
- **The real channel when publishing.** `publishing.publish` and `republish` get the channel of the request (`user` or `api`) instead of the fixed `"user"`, so a version published with a token says `api` in "Published by" (`components/origin.js` knows `user`, `api` and `mcp`; nothing to add). Guards and agents already took the channel of their route.
- **The kinds** (fixed words, at most 32 characters): `created`, `renamed` (`from`, `to`), `settings_changed` (`fields`), `node_added`, `node_changed` (`node`, `node_kind`, `fields`, `was` on a rename), `node_removed`, `edge_added`, `edge_changed` (`fields: ["style"]`), `edge_removed` (the two node names and ports), `draft_saved` (agent: `fields`), `published` and `republished` (`version`, `from_version`), `discarded` (`version`), `deleted` (`name`), `activated` and `deactivated` (an agent; a guard attachment), `attached`, `detached`.
- **`data` holds names only**: the names of nodes, ports and fields, the version numbers, the names of the object. A setting is told by its key (`url`, `body`), never by its value; a description by the word `description`. `clean` stays the safety net.
- **Guard attachments are told on two objects**: on the guard (`attached`, `detached`, `activated`, `deactivated`: where it is attached and for which scope) and on the pipeline or action that holds it (`guard_attached`, `guard_detached`, `guard_activated`, `guard_deactivated`: which guard). An attachment acts at once and is not versioned, so it is the only trace of it in the holder's log.
- **The observe door** (`graph/observe_service.py`) writes `settings_changed` (`fields: ["observe"]`) and, with `publish`, `published` for the channel it is called by.

## Addendum 2 (2026-12-01): the open editor notices a change (card #255)

No new event and no server code: the open pipeline or action editor listens to `definition.changed` for its own `object_type` and `object_id` (`editor/error-output-sync.js` `followDraftChanges`, rules in `editor/draft-follow-model.js`).

- **Own change.** `http.js` `request` counts the writes of the page (not GET): in flight and the time the last one ended. An event while a write is in flight, or within 2 seconds after the last one, is the editor's own echo and shows nothing. Not a request id: the channel `user` is the same for the editor and for a second browser, so the channel cannot tell them apart. A foreign change inside that window is not noticed (the next one is).
- **Foreign change, nothing being edited:** the editor calls its `load()` at once (the nodes appear live) and shows a short info bar "The draft was changed by {actor}." (4 seconds). **Busy** (a window is open, or a drag or connection gesture is running): the bar stays with the button "Refresh", which calls `load()`. An open window blocks the page behind it, so the button works once the window is closed.
- **Not built:** the agent editor and the guard editor (the agent editor already reloads on `agents.changed` without overwriting typing; `guards.changed` is not in `EVENT_TYPES`), a `revision` counter and a 409 on a stale write (the owner decided: first only notice and refresh).
