# ADR-191: Graphs and the board are read from snapshots identified by content hashes

**Status:** Accepted  
**Date:** 2026-12-19  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-011](011-board-interactions-sse-and-pointer-dnd.md) (the events of graphs carry the hash of what they describe), [ADR-070](070-versions-of-actions-and-pipelines.md) (the draft gets a stored render form next to the published versions; publishing and the fingerprint are not changed)  
**Amended by:** —  
**Relates to:** [ADR-190](190-pages-load-by-priority-from-a-server-rendered-manifest.md) (the page manifest renders the snapshot hash; this ADR is its server side), [ADR-192](192-caching-layers-and-what-may-never-be-cached.md) (validators, `TtlCache`, the commit tap's tags), [ADR-193](193-one-event-stream-per-browser-shared-by-its-tabs.md) (events with hashes), [ADR-194](194-data-in-the-browser-never-outlives-the-login-session.md) (every response is `no-store`), [ADR-094](094-one-process-per-data-directory-lock.md), [ADR-189](189-performance-budgets-are-counted-not-timed.md) (counted budgets)  
**Implemented in:** not yet. Implementation follows in separate pull requests. Planned: a migration for `graph_snapshots` and `graph_snapshot_rev`, `openartifact/snapshots/` (`canonical.py`, `graph_snapshot.py`, `store.py`, `commit_hooks.py`), `openartifact/tasks/manifest.py`, `openartifact/api/snapshots.py`, the session class in `openartifact/database.py`, `openartifact/event_catalogue.py`  
**Affected chapters:** the arc42 chapters 05.03 (backend components), 06 (runtime view) and 10 (a performance scenario) are updated with the implementation  

### 1. Title

How does the server hand the graph editor, and the board's structure, everything they need for the first paint in one cheap, cacheable, verifiable read, and how is it guaranteed that what is handed out is never older than the data?

### 2. Context

#### 2.1 What the code does today

The owner's principle is that the editor reads a snapshot "without re-validating or re-computing the layout". The code shows that **reading a graph does neither.** `GET /api/pipelines/{id}` reads nodes and edges, puts the stored columns into `NodeRead`, and adds the definition name and placement numbers. Positions are stored columns. Validation (`/check`, 73 ms, 92 SQL) is not on the load path. The read costs 8 to 10 SQL statements and 7 to 12 ms in isolation. The 150 ms it shows inside the page is contention on the one event loop.

The one repeated cost is `draft_changed` (`publishing.draft_changed`): it reads the whole graph a second time and hashes it. In the lists it runs once per graph: 36 SQL for 11 actions.

So the honest gain of a stored snapshot is **not** "no layout or validation work". It is:

1. One row instead of 8 to 10 statements, and a validator that costs one row read: the client cache sends `If-None-Match` and gets `304` with no body, or needs no request when the page manifest already carries the current hash.
2. **No second wave of contract calls.** The editor reads the contract of every placed action with one request each (`GET /api/actions/{id}/contract`). Measured: a second wave after the graph; aborting it gives -72 ms, delaying it +305 ms.
3. Lists whose cost no longer grows with the number of graphs.
4. A stable identity (a hash) that events, `ETag`, other tabs and automations can all quote.

Items 2 and 4 are why this is worth building. Item 1 alone would be small (a zero-cost `/api/node-types` body gave no change on localhost). The design stays as small as the principles allow.

#### 2.2 What already exists

| Existing | Used as |
|---|---|
| `graph_versions` (frozen JSON of `graph_of` plus `fingerprint` per published number) | the published side; unchanged |
| `fingerprint` (`graph/versions.py`) | **not** the identity: it ignores position, size, line style and label, so a moved node would not change it and a cached layout would go stale |
| `draft_changed` | computed once at refresh time and stored, not on every read |
| `graph_of` (`graph/content.py`) | the starting point of the builder |
| `contract_of` (`graph/contract.py`) | the reference the embedded contract must equal (equivalence test) |
| `GraphRepository.touch` | sets `updated_at` only: **not** a hook point (2.3) |
| change log `record_for` and the event `definition.changed` | stay; written only when a *named field* changed, so a pure move tells no tab |
| publish-after-commit pattern (`card_watch.py`: `after_commit`, `after_soft_rollback`) | the pattern for the event that carries the hash |
| lanes with counts, rendered by the server (`tasks/lanes.py`, `templates/components/lane.html`) | the board structure already half exists |

#### 2.3 Why the existing hook points are not enough

`touch` is called by the routes, not by the repository's mutators, and not by every writer:

- `rename_graph` changes name, slug, purpose, description and tags and never calls it. Tags are written by `page_tags/service.py`, including a bulk `update(Graph)`.
- `create` and the guard service (`guards/service.py`) call no `touch`.
- Publishing changes `published_number` and `graph_versions` and never touches the nodes.
- The repository changes **other graphs** as a side effect (`_sync_use`, `_sync_definition`, `_touch_ids`): an action's *On Fail* flag travels into the pipelines that use it. A rename of an action changes the label every placing pipeline shows.
- Graph rows are also written by 20 alembic data migrations.

A design that depends on every caller remembering a function is not safe here. Correctness must rest on the database, and freshness on one choke point.

#### 2.4 The board

- `effective_lanes` (`tasks/lanes.py:65`) already derives lanes, collapsed state, order and counts: one grouped count plus the lane rows plus the lane meanings. `/api/lanes` is 4 SQL, 4.9 ms. On the isolated copy (516 cards) the grouped count is 1.09 ms and "ids of the cards in collapsed lanes" is 0.06 ms, both from indexes.
- **The count contradicts the principle "the count is known first".** It counts archived cards (`effective_lanes` filters `technical = false` only, and archiving keeps `tasks.status`). In the copy a lane renders 362 with 3 placeholders and holds 0 visible cards; the browser corrects it after the cards arrive. `deletable` uses the same number on purpose and keeps it.
- Every board write goes through one service, `ArtifactService` (`tasks/service.py`), and the lane functions. Raw writes exist in three places: `card_sweeper.archive` (`update(Task)`), the lane delete that moves technical cards, and `tasks/repository.py`. The engine writes `tasks.execution_seq`, a column no manifest shows.
- `GET /api/tasks` has no lane filter (`api/tasks.py`, `list_tasks`), so collapsed lanes ship every card: 108 KB.

#### 2.5 Events

`EventBus` ids are a process-local counter and there is no replay. A slow subscriber is dropped and the browser resyncs from the REST API. Events are hints; the truth is a read. A hash in the event plus an `If-None-Match` read turns every resync into a cheap `304` when nothing was missed.

### 3. Decision Drivers

- The owner's rule: a snapshot is trusted blind only if it is written in the same transaction as the change and carries a version key. A key mismatch means re-render once, never show.
- Bytes on the tunnel dominate; the contract wave is a measured cost.
- Correctness must not depend on remembering a call (2.3): there are writers in routes, the assistant, guards, tags, migrations and cross-graph side effects.
- The simplest thing that works: SQLite, one process (ADR-094), no new service, no background rebuilder on the hot path.
- Interface-ready for deltas and 3,000-node graphs, but not built (the largest graph here has 19 nodes).
- **A validator may never be wrong.** A wrong `304` serves a wrong board. That is the worst failure for this owner.
- Deterministic tests, no timing ([ADR-189](189-performance-budgets-are-counted-not-timed.md)).

### 4. Considered Options

**A. Columns on `graphs`.** Rejected: `list_all` and `session.get(Graph, ...)` read the row on every list, `describe` and check; a published version is up to 32 KB, so every list would drag every body through SQLite pages.

**B. A separate table, invalidated by database triggers, refreshed in the commit (chosen).** The triggers delete the row when anything it depends on changes. A hook in the application's session commit writes the fresh row in the same transaction. A reader that finds no row builds the answer from the tables and asks for a repair. Correctness (never stale) comes from the triggers and holds for every writer, raw SQL and migrations included. Freshness (never missing) comes from the hook.

**C. Derive on read, cache in memory by content hash.** Rejected for graphs: the owner decided "written when changed, trusted on read"; an in-memory hash dies with the process, so the first read after each restart has no `ETag`; and the embedded-contract answer would need the same invalidation bookkeeping, without the database guard.

**D. Store the board manifest.** Rejected: the numbers cost about 1 ms to derive, and a stored copy would need a write on every card move, with the same drift risk and no gain.

**E. A cards revision as the board validator (epoch plus a counter bumped by the commit tap). Rejected.** It was designed in detail and dropped, because the response of the board has more inputs than card rows, and a counter that misses one serves a **wrong board with a `304`**:

| Input of the board response | Why a table counter misses it |
|---|---|
| personal setting `mark_resolved_references` (`personal_settings.py`) | stored in `app_settings` per person; it changes previews and body segments, and the page answers `settings.changed` with a reload |
| `tasks.updated_at` through `execution_seq` | `last_activity` (a sort criterion and a rule fact) reads `max(activity, comments, tasks.updated_at, created)`; starting an execution refreshes `updated_at` through `onupdate`, while the sweeper keeps it on purpose |
| a writer in a second process (ADR-094) | a counter that only the tap bumps has no time bound at all: the old validator answers `304` until restart |
| card rules and the clock | marks and phase change with time and no write |
| lane state | the card set of `lanes=expanded` depends on `lanes.collapsed` |
| references to other cards | `#12` in a body shows card 12's title |

Every extra table, setting or exclusion makes the list longer, and a list that must stay complete forever is a trap. The validator for the board is therefore computed from the **response body** (5.5): correct by construction.

### 5. Decision

#### 5.1 The graph snapshot: content

One snapshot per graph (pipeline or action) holds what the editor needs to **draw**:

```
own   = { "v": 1,
          "graph": { id, name, slug, kind, purpose, description, tags, published_number, draft_changed },
          "nodes": [ { id, kind, stage_id, name, definition_id, seconds, config(effective), number, x, y, width, height,
                       fail_enabled, agent_name } ... sorted by id ],
          "edges": [ { id, style, source_slot, target_slot, source_id, source_port, target_id, target_port } ... sorted by id ] }
card  = { id, name, slug, kind, purpose, fail_enabled, version, running, draft_changed, inputs, outputs }
kinds = { "<kind id>": <descriptor: ports, behaviour, icon, header, settings schema; English source text> ... only the kinds this graph uses }
```

- `own` is the node and edge data of `graph_of` plus the placement `number`, minus what the first draw does not need: the mock and its cases, observe mode, check findings, change log, versions, guard attachments (a separate read). `config` is the effective config, as `NodeRead` has it, so no client rule is needed. **Version 1 carries everything the draw and the inspector need**, prompts and code included: parity with today, no fetch on intent. Revisit only if a real snapshot exceeds 32 KB gzip (the largest here is 30 KB raw).
- A node carries `definition_id` only. The name, slug, On Fail state and contract of the definition are **not copied** into the placing graph. They live in the definition's own row as `card` (`inputs`, `outputs`, `version`, `running`, `draft_changed` are exactly `contract_of`). A rename or a publication of an action rewrites one row, not the rows of every pipeline that places it.
- Nodes and edges are sorted by id, so equal content gives equal bytes. Text is language-neutral; names are user data. No `updated_at`.
- **`kinds`.** The draw needs the ports, behaviour, icon and header of every kind a node uses. The snapshot carries the descriptors of the kinds it uses, built from `NODE_TYPES[kind].describe()` **without** `localize` and **without** `apply_layout` (the saved arrangement and the `unavailable` flags are overlay data, ADR-192). The descriptors hold the English source text, so one row per graph serves every language. Localized text comes from a per-language `nodes` dictionary container (ADR-190 5.4), and a parity test pins the client overlay `localizeKinds` against `graph/localize.localize` for every kind in German. `kinds` is not stored per graph: it is a pure function of the node-type registry and the kind ids, assembled at read time from an in-process table built at start. Its hash is part of the composite (5.2). The full palette (`/api/node-types`) stays P2.
- **Agent display names.** An agent node shows its agent's name. `agent_name` is a field of the node in `own`, copied from the agent row at refresh time, so the name does not change after first paint. A rename of an agent changes the `own` of every graph that places it, so `agents.name` is in the trigger set (5.3).

The response of `GET /api/{pipelines|actions}/{id}/snapshot` is assembled from stored text without parsing it:

```
{ "mode": "full", "hash": "<composite>", "rev": <n>, "snapshot": <own>,
  "definitions": { "<definition_id>": <card>, ... only the ones this graph's nodes point at },
  "kinds": { "<kind id>": <descriptor>, ... } }
```

One `SELECT` of the graph's row and one `SELECT ... WHERE graph_id IN (definition ids)`: 2 statements however many placements, and 0 contract requests. A definition card that is missing or whose `schema_key` differs is never skipped (5.3).

#### 5.2 Identity, key and `ETag`

- `schema_key = "gs" + SNAPSHOT_SCHEMA + ":" + node_types_digest`. `node_types_digest` is the SHA-256 of what decides `effective_config` and the ports of every kind (the node-type registry, extensions included), computed once at start. A release that changes a default or a port changes the key, and every stored row is stale by key with no migration.
- `own_hash = sha256(schema_key + "\n" + canonical(own))`, and the same for `card_hash`. `canonical` is `json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)` in UTF-8. The stored text **is** the canonical text, so the hash is of the stored bytes.
- The **composite hash** of a response is `sha256(own_hash + "".join(sorted(f"{id}:{card_hash}" ...)) + kinds_hash)`, 32 hex characters shown. It is the `ETag` (`W/"<composite>"`; weak, so compression cannot invalidate it) and the `hash` of the body. A change of an action's contract changes the composite of every pipeline that places it.
- Identity is a hash of content, not a counter. `rev` (an integer that grows by one each time the stored hash changes) only orders the snapshots of one graph; it is the sequence a future change log needs.

#### 5.3 Storage, writing and reading

**Tables.** `graph_snapshots` (one row per graph; `graph_id` PK with `ON DELETE CASCADE`, `schema_key`, `rev`, `own_json`, `own_hash`, `card_json`, `card_hash`, `built_at` for diagnostics only). The triggers delete that row, so `rev` and the last hash cannot live in it. A second small table, `graph_snapshot_rev(graph_id PK, rev, last_own_hash)`, is touched by no trigger. The refresh reads it, compares the new `own_hash` with `last_own_hash`, and bumps `rev` only when they differ.

**Classification: `graph_snapshots` is content data and belongs in `VISIBLE_TABLES`** (`engine/storage.py`). It holds a full copy of every graph, prompts and code included. `TECHNICAL_TABLES` is documented as bookkeeping "nothing in them grows", which this is not. `DERIVED_TABLES` is for tables SQLite derives (`handbook_fts`) and is pinned by `tests/test_handbook_store.py`, so an entry there would break that test. `VISIBLE_TABLES` is also the one class that counts the text in the storage figures. The table is in backups (the staged copy takes the whole file) and in every delete path (the graph delete, delete-my-data and the data clean already cascade). A test deletes a graph and a whole data set and asserts no snapshot text survives. `graph_snapshot_rev` holds only counters and hashes and is `TECHNICAL_TABLES`, one row per graph; the comment of that set is adjusted in the same change. `tests/test_data_storage.py` (`test_every_table_is_classified...`) gains the new table in the visible set; `tests/test_handbook_store.py` stays unchanged and its disjointness is re-confirmed. The change touches `engine/storage.py`, so it needs its own independent review before it merges.

**Triggers (the safety net, in the same migration).** `AFTER INSERT/UPDATE/DELETE` on `graph_nodes` and `graph_edges`, `AFTER INSERT` on `graph_versions`, and `AFTER UPDATE OF name, slug, kind, purpose, description, tags, published_number` on `graphs` each run `DELETE FROM graph_snapshots WHERE graph_id = <the affected graph>`. `updated_at` and the observe counters are not in the list, so `touch()` does not fire them. A ninth trigger, `AFTER UPDATE OF name ON agents`, deletes the rows of the graphs whose nodes name that agent (through `json_extract` on the node config; if `config` is not JSON text there, the agent-name field is dropped from `own` and the editor keeps its name lookup). SQLite fires triggers for cascaded foreign-key deletes. Consequence: **a row that exists is current**, for every writer: a route, the assistant, a guard, a tag, a bulk `update(...)`, `restore`, raw SQL, a migration. A writer that cannot be found can produce only a missing snapshot, never a stale one.

Why this is enough: the snapshot is a pure function of the rows of `graphs`, `graph_nodes`, `graph_edges`, `graph_versions` and the node-type registry. The cross-graph reads are deliberately not in `own`, so no dependency table and no fan-out are needed. A purity test records every statement the builder issues and fails if it touches any other table.

**Refreshing in the commit.** `database.py` builds sessions with `async_sessionmaker(... class_=AsyncSession ...)`, and every service and route opens them through `new_session`. The shared maker gets a thin subclass `OpenArtifactSession(AsyncSession)` that overrides `commit()`:

1. Sync-session listeners (`after_flush`, `do_orm_execute`) set a flag when a mapped instance of the four tables (or `agents.name`), or a DML statement on them, was flushed. No flag, no extra work: card commits and engine commits pay nothing.
2. At `commit()`, if flagged: flush, select the graphs without a row (the rows the triggers just removed in this very transaction), build and insert each missing snapshot, update `graph_snapshot_rev`, then `super().commit()`.
3. After the commit, publish `graph.snapshot` for each snapshot whose hash changed; `after_soft_rollback` drops the pending list.

The rule check has already happened: the refresh runs only when the route reaches `commit()`, after the rules of `graph/rules.py` passed. A rolled-back change builds nothing. The build runs after the writes, so the transaction already holds SQLite's write lock. This holds **only for the in-commit refresh**: the engine uses default pysqlite transaction control (no `BEGIN IMMEDIATE` hook), SELECTs hold no read snapshot, and a later INSERT upgrades nothing. A reader or repair therefore *can* store an old snapshot over a newer one unless it takes the write lock first (see Repair; a probe showed `source: new snapshot: old`).

**Failure policy: open.** If the build raises, the error is logged and counted (`snapshot.refresh_failed`), the user's edit commits anyway, the row stays missing, and a repair is scheduled (one per graph, single flight). A snapshot is derived data and must never cost a user their edit.

None of the call sites of 2.3 changes. `touch()` stays as it is.

**Reading.** `SnapshotStore.read(session, graph_id)`: the row exists and `schema_key` equals the running key: use it. Otherwise build the answer in memory from the tables (the same builder), serve it **without storing**, count `snapshot.miss`, and schedule one repair. A `GET` never writes. A row with a different key is never served.

**A partial `definitions` map is never served.** For each definition: row present and key equal, use it; otherwise derive that definition's card in memory from `contract_of`, count `snapshot.miss`, and schedule its repair. The composite is the one a complete read gives. A test deletes one card row, and one with a wrong key, and asserts the response and the composite equal the full derivation and equal the stored values after repair.

**Repair.** The repair, and any other path that writes a snapshot outside a user commit, runs in **one write transaction that takes the write lock before it reads**: `BEGIN IMMEDIATE` through `connection.exec_driver_sql`, or a no-op DML such as `UPDATE graph_snapshot_rev SET rev = rev WHERE graph_id = :id` before the first read. Inside it re-checks that the row is still missing, builds and inserts. Alternatively it compares an input stamp (the `own_hash` of a fresh build) inside the write transaction and aborts on a mismatch. A repair that raced a writer stores nothing stale. The deterministic race test (section 5.9) must exist before the repair is built.

**Startup.** After the migrations, `lifecycle` runs `refresh_all` (all graphs, one transaction; a few ms for 14 graphs and 141 nodes), so a new release, a restored backup or a data migration starts with every row present.

#### 5.4 The single write-path invariant for graphs

> Every change that can alter a graph's draw data deletes the graph's snapshot row (triggers), and every commit that follows restores it (session hook). A reader never serves a row whose key differs and never writes.

| Write path | Safety (triggers) | Freshness (commit hook) |
|---|---|---|
| Browser editor: create, rename, tags, delete, node and edge changes, publish, discard draft, republish | yes | yes |
| Integration API `/api/v1` and MCP: cannot edit a graph; observe mode and publish go through the repository | yes | yes |
| Assistant draft tools (`assistant/tools_graph_edit.py`) | yes | yes |
| Guards (`guards/service.py`) | yes | yes |
| Cross-graph side effects (`_sync_use`, `_sync_definition`, `_touch_ids`) | yes, per affected graph | yes; the refresh covers every missing row |
| Tags (`page_tags/service.py`, bulk `update(Graph)`) | yes (`UPDATE OF tags`) | yes (`do_orm_execute`) |
| Automations, card rules, sweeper, executions | never write graph tables (grep: `GraphNode(`, `GraphEdge(`, `GraphVersion(` appear only in `graph/repository.py` and `graph/publishing.py`) | n/a |
| Alembic data migrations (20 of them) | yes, once the triggers exist | no: startup `refresh_all` |
| Restore from a backup | yes | startup `refresh_all` verifies keys |
| A writer nobody has written yet | **yes** | at worst the row is missing and `snapshot.miss` counts it |

A missed path is caught five ways, all deterministic:

1. Database level: the triggers. A missed path leaves a missing row, never a wrong one.
2. Counters `snapshot.miss` and `snapshot.refresh_failed`; after every mutator in the test suite `snapshot.miss` must be 0.
3. An enumeration test: the public coroutines of `GraphRepository` are split into `READS` and `MUTATORS`; a method in neither fails the test. Each mutator, `publish`, `republish`, `discard_draft`, `page_tags.assign`, the guard create and an agent rename run through a real `OpenArtifactSession`; afterwards the stored row equals a fresh build.
4. A static writer scan: an AST test fails when any module outside an allowlist (with reasons) constructs `GraphNode`, `GraphEdge` or `GraphVersion`, assigns a column of `Graph`, or builds `update` or `delete` on those tables.
5. A sweep: `snapshots verify` (a CLI and a fixture at the end of every e2e test and in the nightly run) rebuilds every graph and compares.

#### 5.5 The board: structure facts from one module, the validator from the body

**The board structure ships first as one module, `openartifact/tasks/manifest.py`, without a cache and without the commit tap.** It is derived on read from three cheap queries on every page render and every `GET /api/board/manifest` (about 1.2 ms, constant in the number of cards):

```
manifest = { "v": 1, "hash": "<sha256 of the rest, 32 hex>",
             "lanes": [ { id, status, title, position, hue, style, collapsed, visible_count, artifact_count, deletable, meaning } ... in board order ],
             "collapsed_cards": { "<lane id>": [ [card id, number], ... ] } }   // collapsed lanes only, visible cards only, in board order
```

- `collapsed_cards` is `[id, number]`: the strip draws one number icon per card (digits and shape come from the highest number of the lane). The title is on-intent data. The order is the **board order** of `tasks/repository.py` (`board_order`: lane, pinned first, position, newest first), so the server-rendered strip equals what the board draws.
- `visible_count` is non-technical, **non-archived** cards. It is a bug fix: the HTML, the placeholders and the first-paint count use it. `artifact_count` keeps today's meaning because `deletable` needs it. `LaneRead` gains the field. The page render and `GET /api/board/manifest` call the same function (parity test); `effective_lanes` keeps its signature.
- The page render passes the manifest, so lane, count, collapsed class, placeholders and the strips are in the HTML. The strips come **from the HTML only**: there is no separate request for them.
- **Staged data.** `GET /api/tasks` gains `lanes=expanded` (the only value; any other is 422) using the card's lane. There is no collapsed-lane request and no `fields=strip`: the strips of collapsed lanes come only from the server-rendered HTML. The first load is `?lanes=expanded&body=preview`: the cards of the expanded lanes only. **Expanding a collapsed lane is one request**, `GET /api/tasks?lane=<id>&body=preview` (one lane id, 404 or 422 for an unknown one; not combined with `lanes=`). Titles of collapsed cards come on intent from `GET /api/tasks/{id}` or a batch `?ids=...&fields=title`, cached by the client. No request per lane: HTTP/1.1 has six connections per origin and one is held by the event stream. On the copy, collapsed lanes hold 53 of 73 active cards, so the first load shrinks accordingly; the budget file states the figure.
- **The board's validator is a weak `ETag` computed from the response body** (`/api/tasks` and its lane-filtered variants). It is correct by construction: any change of a state, label, question, watch, personal setting, rule, field, lane, reference, `last_activity` or the clock-based marks changes the body and so the ETag. A matching `If-None-Match` answers `304` with no body. **The query still runs**: a `304` saves tunnel bytes, not server time. Server time is cut elsewhere: the per-card body-preview N+1 in `/api/tasks` is removed, and the first load covers the expanded lanes only. A warm board is one conditional request: about 40 ms of round trip, the query, the render. That fits the 0.1 s target only with the HTML at the byte budget of ADR-190 5.11. The page manifest does **not** vouch a board ETag, so there is no zero-request path for the board. The editor keeps its zero-request path through the snapshot hash of 5.2, which is correct against every writer (the triggers).
- **No tap adopter for the board.** Option E is rejected (section 4). The commit tap is used for the graph refresh and its events only.
- A later `TtlCache` entry for the manifest (tag `board`, 5 s, single flight, written through at commit) and a `board.manifest` event may be added only if a measurement still wants them, after the tap has had its independent review.
- Every board-visible write goes through `ArtifactService` or `tasks/lanes.py`; the three raw sites are DML on mapped tables, so `do_orm_execute` sees them. The sweeper archives in bulk and publishes only `board.updated` and `board.resync`.

#### 5.5.1 The commit tap is the riskiest piece

The `AsyncSession` subclass sees every commit of every session of the process, the engine's included. It gets an **independent review at the high level** (a reviewer who did not write it, reading `database.py`, the listeners and the failure paths) before any hook is registered. It is built **empty first** (no hook, tests of the tap itself), and the graph refresh and the events are registered one area at a time. Everything here that rests on the tap fails open: if the tap is bypassed or raises, the writer's commit succeeds and the damage is a missing row, never a lost write.

#### 5.6 `changes since hash X`, delta-ready

```python
@dataclass(frozen=True) class Unchanged:  hash: str
@dataclass(frozen=True) class Full:       hash: str; rev: int; body: bytes          # today: always this
@dataclass(frozen=True) class Delta:      from_hash: str; hash: str; ops: bytes      # reserved; never returned yet

async def etag(session, graph_id: str) -> str | None: ...   # the composite alone (2 cheap statements): what the page manifest renders
async def changes_since(session, graph_id: str, since: str | None) -> Unchanged | Full | Delta: ...
```

HTTP: `GET /api/pipelines/{id}/snapshot?since=<hash>` (and `If-None-Match`, the same question): `304` when equal, else `200`. The client contract, written down now so it can be built later: *a body with `snapshot` is a full state; a body with `delta` is applied to the entry whose hash is `from`; anything else is answered by a plain read without `since`.* Until deltas exist, the server ignores a `since` it cannot serve, which is the same as sending the full body.

Not built, interface-ready: per-node hashes, a change log `graph_snapshot_log(graph_id, rev, from_hash, to_hash, ops)` with a checkpoint every N revisions, and an incremental `refresh(changed_nodes=...)` so a write costs O(changed) at about 3,000 nodes.

#### 5.7 Events carry the hash

Two events, declared in `event_catalogue.py` with `browser=True`, published by the tap after the commit:

- `graph.snapshot {graph_id, kind, hash, rev}` for each graph whose **own hash changed**, so also for a pure move, which no event announces today. An editor compares `hash` with the own hash it holds: equal means "my own write"; different means revalidate with `If-None-Match`. An editor that shows a pipeline also listens for the ids in its `definitions`.
- `X-Graph-Hash`: a write response carries the composite after the write, so the tab that wrote can tell its own event from a foreign one. A `yield` dependency's teardown runs after the response is sent, so the header cannot be set there. Each write route takes the `Response` parameter and sets the header **after `commit()` returns**, from the value the tap left in `session.info`; a test enumerates the write routes of `api/graphs.py` and asserts the header on each. The header is **not** a validator and gives no `304`: the response has no new body, so the cached entry cannot be re-keyed, and the next warm load revalidates with the old etag and reads one full snapshot.
- A failed refresh fails open: no new row, no `X-Graph-Hash`, `snapshot.refresh_failed` counted, the edit committed, a repair scheduled. The client treats a missing header as "revalidate on next use".
- The client maps `graph.snapshot -> graph:<graph_id>` in its cache-tags table (ADR-190 5.6). Existing events stay; `graph.contract_changed` becomes redundant and goes with its last client.
- With no replay, a reconnecting tab revalidates with `If-None-Match`; a missed event costs one `304`. When a tab may skip it is ADR-193's rule, bounded by hidden time, because some changes publish no event.

#### 5.8 Bridge: the batch contracts endpoint

Until snapshots land, the editor's second wave (eight single contract calls) goes away with **one** read-only route, `GET /api/{kind}s/{id}/contracts`, returning `{definition_id: GraphContract}` from `contract_of` in a loop of its own session. No table, no trigger, no hook. It is not an alternative to the snapshot, only a way not to wait for it. It is removed with the last client that calls it. Callers outside the load path stay: the editor's own graph contract and `guards.js` ask for single contracts.

#### 5.9 Tests that guard it

Deterministic: in-process ASGI client, a `before_cursor_execute` counter, no sleeps, no wall-clock asserts.

- Reads: `GET .../snapshot` is 2 SQL for a pipeline with 3 placements and 2 with 30; a `304` is 1 SQL and no body. The lists issue the same number of statements for 3 and for 30 graphs.
- Headers: every snapshot and manifest response is `no-store` with a weak `ETag`, a `304` included.
- Equivalence: for every graph of a rich fixture, `card.inputs/outputs/version/running/draft_changed == contract_of(...)`, and every node dict equals what `GET /api/pipelines/{id}` returns for the common fields.
- Triggers (raw `sqlite3`, no ORM): each of the 9 deletes exactly the row of the affected graph; a cascaded delete does; `UPDATE graphs SET updated_at = ...` does not.
- The enumeration, writer scan and `snapshots verify` tests of 5.4; the purity test; `snapshot.miss == 0` after the graph tests.
- Key mismatch: change `node_types_digest`, the old row is not served, one repair rebuilds it, the hash differs.
- **Race tests (gated with `asyncio.Event`, not timed):** a repair session reads the source, a writer commits a change that also deletes the row, the repair then tries to store; the row is absent or equals the new state, never the old. A refresh that raises commits the change, leaves the row missing, counts `refresh_failed == 1`, schedules a repair, and the write response has no `X-Graph-Hash`.
- `rev` is monotonic across a trigger delete, a `restore` and a restart; no trigger touches `graph_snapshot_rev`; the event fires only when `last_own_hash` changed.
- Definition cards: one row deleted, one with a wrong key: the response is complete and the composite equals the stored one.
- `kinds` and agent names: the composite changes when a descriptor changes and when an agent is renamed; no localized text and no `unavailable` flag is in the body.
- Classification: the snapshot text is in the storage figures and in a backup, and is gone after the delete of a graph and of the data set.
- `X-Graph-Hash` is on every write route after the commit and equals the composite of an immediate `GET`; after an own write the next warm load reads one full snapshot.
- Hashes: the same content in another row order gives the same hash; moving a node by 1 px changes `own_hash` and not `fingerprint`; renaming an action changes `card_hash` and the composite of every placing pipeline, not their `own_hash`.
- Events: `graph.snapshot` is published after the commit, not before, not on rollback, once per changed graph, and for a pure move.
- Board structure: the manifest derivation is at most 5 statements for 10 and for 3,000 cards; `visible_count` excludes archived cards and `artifact_count` does not; the HTML of `/` holds the lane count, the `lane--collapsed` class and the strips the manifest says.
- **Board validator.** Each change below gives a `200` with the new body, never a `304` for the old `If-None-Match`: toggling the personal setting `mark_resolved_references`; starting an execution; renaming a referenced card; collapsing a lane; renaming a state; renaming a label; adding an open question; toggling a watch; changing a card rule; changing a field value; moving a child card; a write on a second connection; and, with a controlled clock, a time rule whose threshold passes with no write. An unchanged board gives `304`. The SQL count of `/api/tasks` is flat in the number of cards (the preview N+1 is gone).
- Migration: upgrade creates the two tables and 9 triggers; downgrade removes them; `refresh_all` fills every graph.
- Counters go to logs and a test hook, with no endpoint. Every figure of section 6 is asserted against the budget file.

### 6. Consequences

Budget effect (counted units; "now" is measured, the rest is the ceiling this ADR enables):

| Unit | Now | With this ADR |
|---|---|---|
| Requests before the editor draws | graph, node types, providers, agents, then 8 contracts | one snapshot (graph, contracts, kinds, agent names); the palette and the rest are P2 or P3 |
| Contract calls on load | 8 | 0 (until the snapshot: one batch call) |
| SQL per `GET` graph | 8 to 10 | 2 (`304`: 1) |
| SQL per `GET /api/actions` list | 36 for 11 graphs | constant |
| Bytes on a warm editor load | full graph | `304`, no body; no request at all when the manifest hash matches |
| Warm board | full body | one conditional request, `304` when unchanged |
| First-paint lane count for archived-heavy lanes | 362 shown, 0 visible | correct in the HTML |
| A pure node move reaches other tabs | no event | `graph.snapshot` with the hash |

**Easier:** one place that says what a graph looks like to a viewer; other tabs and automations compare one string; lists stop being N+1; a missing writer is detectable and harmless; a board validator that cannot be wrong.

**Harder:** a write that changes a graph pays one extra build (about the cost of today's `GET`, 8 statements, once per commit); two tables and 9 triggers to maintain (the migration test guards them); every commit of the process passes through the session subclass (the flag check is a dict lookup); two new events and one header; the editor needs a client change to read `definitions` instead of calling `/contract`. The warm board always costs a query on the server and a round trip.

**Not decided / not built:** deltas and per-node hashes; a stored board manifest; splitting very large text settings (an agent prompt is most of a graph's bytes: one graph has 23 KB of config in 15 nodes) out of the snapshot, by a `schema_key` bump when measured; guard attachments in the snapshot; a server cache of `/api/tasks` bodies.

**Limits stated honestly.**

- The gain on localhost is small. The case is the tunnel (bytes, one wave less) and the lists (N+1).
- ADR-094 allows a second process when the file lock cannot be taken. The triggers hold across processes; the commit hook does not. With a second process a snapshot can be missing (served by derivation, repaired) but not stale. The board validator is a body hash, so a second process cannot make it wrong.
- The hook's guarantee ("no missing row after a commit") applies to sessions made by `new_session`. The test suite's own session makers bypass it, which is why reads go through the same fallback and `snapshots verify` exists.
- Open for the editor's implementation: the agent-name trigger depends on how `config.agent_id` is stored; the pull request verifies it.
