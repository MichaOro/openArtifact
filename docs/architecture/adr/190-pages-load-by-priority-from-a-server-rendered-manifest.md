# ADR-190: Pages load by priority from a server-rendered manifest

**Status:** Accepted  
**Date:** 2026-12-19  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-056](056-internationalisation.md) (the dictionary no longer travels inline with every page), [ADR-011](011-board-interactions-sse-and-pointer-dnd.md) (the update "the modules are named in the page": the critical closure shrinks, lazy chunks are named in a manifest, and the early API request is handed to the module by a script, not by `<link rel="preload">`)  
**Amended by:** —  
**Relates to:** [ADR-191](191-graphs-and-the-board-are-read-from-snapshots-identified-by-content-hashes.md) (snapshots and the board validator), [ADR-192](192-caching-layers-and-what-may-never-be-cached.md) (server caches, validators, the header policy table), [ADR-193](193-one-event-stream-per-browser-shared-by-its-tabs.md) (events that invalidate the client cache), [ADR-194](194-data-in-the-browser-never-outlives-the-login-session.md) (privacy: scope, layers and wipe of every client cache), [ADR-188](188-static-files-are-served-before-the-middleware-stack-precompressed.md) (static delivery and compression), [ADR-131](131-core-distributions-slots-and-discovery.md) (the page-modules manifest this one follows), [ADR-180](180-the-archive-is-filtered-ordered-and-paged-on-the-server.md) (paged archive), [ADR-189](189-performance-budgets-are-counted-not-timed.md) (counted budgets: `tests/perf_budget.json` is the one source of every number here)  
**Implemented in:** not yet. Implementation follows in separate pull requests; the modules named below are the planned owners.  
**Affected chapters:** guide [i18n](../../guides/i18n.md); the arc42 chapters 05.04 (frontend components) and 10 (a scenario "first visible content") are updated with the implementation  

### 1. Title

How does a page decide what to load first, what to load when the user reaches for it and what to load in the idle time, and where does it learn that from?

### 2. Context

The owner reaches the live instance through an SSH tunnel: HTTP/1.1, about 40 ms round trip, about 150 KB/s. A recorded cold board load made 240 requests and moved 2,309 KiB; DOMContentLoaded came after 17.8 s and 19.6 s. On that path **bytes dominate, then the number of requests.**

Measured on a copy of the live data:

- Static files paid routing and four middleware layers: 240 ms of the cold board time. [ADR-188](188-static-files-are-served-before-the-middleware-stack-precompressed.md) removed that.
- Of the cold board time, about 410 ms is the transfer of 190 modules and about 260 ms their compile and evaluation. An early data request alone gains 115 ms on the board and nothing on the editor, because the six HTTP/1.1 connections are full of module requests. It pays only together with fewer modules.
- Late calls do not gate the board: `/api/runs` delayed by 1,000 ms moves the ready time by 24 ms, and `/api/node-types` costs 15 ms of server time. The ready path of the board is the first wave of settings calls plus one `/api/tasks`.
- The dictionary is 225 KB of the 387 KB board HTML (58 %). On localhost it costs about 7 ms; on the tunnel about 1.5 s.

What the code does today (on `develop` after the first-paint work of the ADR-011 update):

- The board's static closure is about 199 modules, 1,299 KB raw, 447 KB gzip in a scan made for this decision. The budget file of [ADR-189](189-performance-budgets-are-counted-not-timed.md) holds the numbers of record (190 modules for the board, 201 for the pipeline editor). Only eight `import()` edges exist in the front end, so almost every dialog, tab and editor tool is in the first load. `ModuleGraph` (`openartifact/web/static.py:118`) lists static edges only, on purpose.
- The assistant is not in the shell's static closure, but `static/js/main.js` imports five of its modules on every page: 27 modules, 166 KB raw, 138 KB found nowhere else. Three pages import `assistant/ui-context.js` statically only to register a screen reader.
- Every page inlines the whole dictionary (`templates/base_bare.html:10`, `i18n_json` in `i18n/web.py`). It is never cached.
- The first API request leaves after the module graph: `startBoard` runs at the end of `tasks/main.js` (:1076) and the editor's `prefetchGraph` (`editor/api.js`) after about 200 modules.
- Already on `develop`: the widths of collapsed lanes are CSS, the lane header and the Runtimes tab are drawn from what the server knows, and `tests/e2e/test_first_paint_structure.py` guards that nothing changes after first paint. Still drawn by script: the strip of a collapsed lane (`<ul data-lane-strip>` is empty in `templates/components/lane.html`) and the cards.
- All JSON requests go through `send` in `static/js/http.js:62`. API answers carry no `ETag`; only static files do.

Where the code contradicts the owner's principles (to read before the decisions):

| Assumption | What the code says | Consequence |
|---|---|---|
| The editor shows the graph from the snapshot and the palette comes later | Drawing needs the kinds: the canvas asks for the ports, behaviour and icon of every node, and `startEditor` awaits the node types and the agent names before it builds | The snapshot carries the descriptors of the kinds it uses and the agent names (ADR-191); the full palette is P2 |
| Collapsed lanes need only ids | The strip draws a number icon per card: it needs `id` and `number`; the title is the tooltip and accessible name | The HTML carries `[id, number]` per card of a collapsed lane; titles come on intent |
| Keys only templates use need no shipping | Only 410 of 3,337 keys (12.6 %) are used by no JavaScript; the board needs 1,220 keys (70 KB), the editor 1,646 (110 KB) | The big win is the split by page and chunk, not dropping server-only keys |
| "Collapsed or expanded navigation is what the server knows" | It is `localStorage`, applied by a blocking head script before first paint: no flash today | It stays there. A preference cookie would ride on all 240 requests |
| ADR-056: "the dictionary (about 60 KB) travels with every page" | It is 218 KB for English and larger for German | This ADR amends ADR-056 with the real figures |
| A browser-session marker cookie scopes the client cache | The sign-in cookie is HttpOnly | ADR-194: a server-rendered binding replaces the marker |

### 3. Decision Drivers

- **Bytes first on the tunnel.** 150 KB/s means 1 KB is 6.7 ms. A feature that is not on screen must not cost bytes before first content.
- **No jumps.** What the server knows is rendered. Nothing structural appears or changes after first paint. This includes the STOP banner, the missed-notification count and the startup findings.
- **One source for every number.** `tests/perf_budget.json` ([ADR-189](189-performance-budgets-are-counted-not-timed.md)). A target is raised only with a platform-floor proof (5.11).
- **Data, not code.** Priorities, intents and prefetch order are declared per page and read by one scheduler.
- **Six connections per origin for the whole browser, one of them the event stream.** Background work has a browser-wide cap.
- **No build step** unless the evidence demands it.
- **The server stays the authority.** A cache or a snapshot never decides validity.
- **Deterministic guards.** Counters, orders and static graphs, not milliseconds.

### 4. Considered Options

- **A. Lazy loading, a manifest and a priority plan on the existing static route (chosen).** Native ES modules stay. Features that are not on the first screen become named lazy chunks. The server renders a per-page manifest. One scheduler loads by declared class. A browser-side resource cache removes repeat bytes.
- **B. A bundler for the critical closure.** Rejected. Bytes do not fall, because the unused features stay inside the bundle. It breaks the rule that a distribution's module and the core's module are one instance (`ui/modules.py`, ADR-011), and the `ModuleGraph`, the build fingerprint and the unit tests would need a second mode.
- **C. A service worker as cache and scheduler.** Rejected. ADR-011 states there is no service worker by design (a LAN address over plain HTTP is no secure context), it is a second place with cache rules, and its update lifecycle is its own source of stale-UI bugs.
- **D. A single page application shell.** Rejected for now. It is a rewrite of 390 modules and of the server-rendered pages ADR-010 chose. The idle prefetch of 5.2 gets most of the warm-navigation effect.

### 5. Decision

Option A. The parts below name the module, the interface and the guard of each block.

#### 5.1 The page manifest: what the server knows, it renders

| Fact | Source | Rendered as |
|---|---|---|
| Sidebar entries, active one | `NavigationRegistry` (`web/navigation.py`) | HTML (unchanged) |
| Tabs by role | page regions and `is_operator` | HTML (done for the Runtimes tab) |
| Board lanes: id, title, count, collapsed, style, hue | `service.lanes()` | HTML (unchanged) |
| Cards of collapsed lanes | `board.js` strip | `<li data-task-id>` rows with `number` in the lane markup, in the board order of `tasks/repository.py` |
| Board count of a lane | `lane__count` counts archived cards too: in the copy a lane shows 362 and holds 0 visible | `visible_count`, which excludes archived cards. `artifact_count` and `deletable` keep today's meaning |
| Count and page size of archive, lists, dashboards | `X-Total-Count` (ADR-180); `data-page-size` on the executions page | `data-total`, `data-page-size` on the list root |
| STOP state, board states, labels, sort rules, personal board view | first wave of settings calls | inline data, each at most 4 KB |
| Graph snapshot (pipeline, action) | ADR-191 | the composite hash in the manifest |
| STOP banner, missed-notification count, startup findings | asked before first content today | HTML at a fixed size |

The structure of the board (lanes, strips, counts) is HTML, not JSON: it must exist before any script runs. The strips come **from the HTML only**. There is no separate request for them. Titles load on intent. **Expanding a collapsed lane is one request**, `GET /api/tasks?lane=<id>&body=preview`, answered on its own validator without refetching the other lanes.

The rest is a data block like `page-modules`, made by a template function `page_manifest_json(page_id)` next to `page_modules_json`:

```html
<script type="application/json" id="page-manifest">{
  "v": 1, "page": "board", "build": "v0123456789ab", "lang": "de",
  "dict": ["/static/v0123456789ab/i18n/de/common.json", "/static/v0123456789ab/i18n/de/board.json"],
  "items": {
    "cards":     {"kind": "data",  "class": "P0", "url": "/api/tasks?body=preview&lanes=expanded", "early": true, "cache": true},
    "board-core":{"kind": "module","class": "P0"},
    "dnd":       {"kind": "chunk", "class": "P1", "chunk": "board-dnd", "intent": "pointerenter .task-card"},
    "dialog":    {"kind": "chunk", "class": "P2", "chunk": "artifact-dialog", "intent": "pointerenter .task-card; focusin .task-card"},
    "assistant": {"kind": "chunk", "class": "P1", "chunk": "assistant", "when": "open", "intent": "pointerenter #assistant-open; focusin #assistant-open"}
  },
  "chunks": {"archive-view": {"urls": ["/static/v0123456789ab/js/tasks/archive-view.js"], "css": [], "dict": "/static/v0123456789ab/i18n/de/archive.json"}},
  "inline": {"/api/board/states": [], "/api/board/labels": [], "/api/board/sort": {}},
  "next": [{"area": "pipelines", "p1": ["/api/pipelines?limit=24"]}]
}</script>
```

**The board has no vouching validator.** The manifest carries no `etag` for `cards`. A card (`TaskRead`) shows far more than the card rows hold: state and label names, open questions, last activity, lane time, watches per person, marks and phase from rules and the clock, previews that depend on a personal setting, and the progress of its children. A validator rendered into the HTML that misses one of these inputs would show a wrong board with no request at all. The board's data responses therefore carry a **weak ETag computed from the response body** (ADR-191 5.5, ADR-192 5.2). A matching `If-None-Match` answers `304` with no body. The warm board is **one conditional request per lane filter**: about 40 ms of round trip, plus the query, plus the render. It is never zero. The editor keeps its zero-request path, because its validator is a trigger-maintained snapshot hash that is correct against every writer (ADR-191).

The priorities are data: one YAML file per page, `openartifact/ui/pages/<page>.yaml` (the precedent is `ui/forms/*.yaml`), holds items, classes and intents. The chunks (what a name means) live in one JS registry (5.3). The server reads both at start and fails on a chunk name that is not in the registry, a URL that is no GET route, or an inline item over 4 KB.

#### 5.2 Priority classes, intent and idle prefetch

| Class | Meaning | Starts when | Examples |
|---|---|---|---|
| P0 | What the user expects to see first | at once | structure, first screen of data, the modules that draw it |
| P1 | What the user can touch on the first screen | when P0 is answered (`aria-busy="false"`) | drag, select, row actions |
| P2 | The likely next step | idle (2 s timeout) after ready, or on intent | dialogs, palette, tabs, archive |
| P3 | The rest, including other areas | idle after P2; only if `saveData` is off and the tab is visible | other areas' P1 data and modules (not the assistant) |

Module `static/js/loading/plan.js` (pure core `plan-model.js`): `createPlan({items, concurrency = 2, now, idle, input})` with `start()`, `bump(name, reason)`, `pause(ms)`, `state()`. Rules, each a deterministic test on the model:

- A class starts only after the one before it has no pending item, except by `bump`. An intent moves an item to P0 and starts it at once.
- Background concurrency is at most 2 per origin, browser-wide, by a Web Locks based cap (`navigator.locks`; the platform has no counting semaphore). With the event stream of ADR-193 and the user's own requests, prefetch never takes all six connections. P0 and a bump are exempt, but early fetches count against the budget. Where `navigator.locks` is missing, the cap is per tab and only P2 prefetch runs. The mechanism (N named locks or a counter held by a leader) is settled by a spike in the implementing pull request.
- Intent (`intent.js`): delegated `pointerenter` (80 ms dwell), `focusin`, `pointerdown` (no dwell), `touchstart`. A rule such as `"pointerenter .task-card"` in the YAML becomes one listener per event type on the page root.
- Idle prefetch across areas (`idle.js`): when P2 is done and the tab is visible, work through `next` one area at a time: its P1 data into the resource cache, then its module closure by `<link rel="modulepreload" fetchpriority="low">`, then its P2. It pauses at once on input (no new item for 300 ms after the last), aborts data prefetch through an `AbortController` per item, and does nothing when `saveData` is on. A started module request cannot be aborted, which is why large items are not prefetched. Order of areas: the sidebar's.
- Per-item cap: idle prefetch takes an item only if its known gzip size is at most 30 KB. Larger items (the palette, big chunks) load on intent only.
- The ceiling is stated in seconds of the measured path: P2 plus P3 prefetch of one page load may occupy at most 3 s (about 450 KB gzip). The number lives in `tests/perf_budget.json`.

#### 5.3 Lazy chunks: a registry the module graph can read

`static/js/loading/registry.js` is data with literal paths; `lazy.js` is the loader:

```js
export const CHUNKS = {
  "assistant":       { load: () => import("../assistant/panel.js"), also: ["../assistant/chat.js", "..."], css: ["/static/css/assistant.css"] },
  "execution-start": { load: () => import("../tasks/execution-start.js"), css: [] },
  "dry-run":         { load: () => import("../editor/dry-run-panel.js"), css: [] },
};
export const lazy = (name) => ({ load(), prefetch(reason), state(), retry() });
```

- `load()` returns one shared promise per name until it settles; a rejection removes it so `retry()` can start again.
- The chunk's whole closure is told at once. A dynamic `import()` otherwise learns its imports level by level, a round trip each. `ModuleGraph` gets `chunk(name)` (a flat URL list), the manifest carries it, `lazy.prefetch()` injects `<link rel="modulepreload" fetchpriority="low">` for it, and `lazy.load()` injects it without the low priority. The chunk's dictionary container and stylesheets are fetched with it, and `load()` resolves after the container is merged, so `t()` is right when the module runs.
- `ModuleGraph` reads lazy edges (`lazy_edges(path)`, literal `import("./x.js")`). A budget test asserts: the static closure of a page entry contains no chunk root; every literal `import()` in `static/js` is a registry entry or on a short allowlist; every registry path exists.
- A failed chunk shows the standard alert of the triggering control with "Try again". After a second failure it offers "Reload the page". A retry through a query string would create a second module instance, so it is never used. A test blocks a chunk with `page.route`.
- Lazy CSS must not leave unstyled markup: dialog markup stays in the HTML while its CSS is lazy. A test asserts that no element of a lazily styled region is visible at first paint.

What leaves the critical closure first (module counts are scan estimates; the budget file holds the record):

| Page | Roots made lazy | Closure before | After |
|---|---|---|---|
| every page | assistant (27 modules; `ui-context.js` split into a 1 KB registry and the rest) | fetched after every page | when the panel opens, or on hover or focus of its button; never on idle |
| execution and runtime logic | `execution-start`, `dry-run`, `runtime-install` | with the page | when the user starts something (intent), then cached |
| board | card-rules dialog, history tab, manifest dialog, archive view, artifact dialog, workbench, comments, fields editor, children overlay, `management-page` | 199 modules, 1,299 KB raw, 447 KB gzip | about 114 modules, 596 KB raw, 213 KB gzip |
| pipeline and action editor | inspector and its controls, mapping tab, guards, dry-run panel, explorer, versions, changes, agent inspector | 214 modules, 1,836 KB raw, 612 KB gzip | about 79 modules, 708 KB raw, 237 KB gzip |
| lists, flow page, executions list | create dialogs, node-type class views, flow details, retention dialog | 77 to 111 modules | to be measured |
| shell | live updates of STOP banner, system overlay and notifications | 44 modules, 249 KB | 10 modules, 31 KB before first content |

The visible state of the shell stays server-rendered at a fixed size; only the event listening and refresh are lazy. Pages hold facades (`lazyFacade("card-rules", ...)`): the first call on a cold chunk shows the dialog's own skeleton. A module that is lazy and on a hot path (`dnd.js`, needed at the first pointerdown) is P1 with an intent, not P2.

#### 5.4 Dictionary containers, derived

The client dictionary is never split by hand. A server module derives containers from three things in the repository: the scanner of `tools/check_i18n.py` (moved to `openartifact/i18n/usage.py`, so the package, the test and the tool share one copy), the `ModuleGraph` and the chunk registry.

- `common`: keys used by the shell's closure (219 keys, 12 KB). `<page>`: keys of the page's static closure not in `common`. `<chunk>`: keys of the chunk's closure not in `common`. A key used by a page and a chunk is in both; a container merges idempotently.
- Server-only keys (410) are in no container; Jinja still uses the full dictionary.
- Dynamic keys: the scanner counts the literal prefix of `t("a." + x)`. Where a key goes through a variable (about 15 call sites), the module declares the prefix with a no-op marker `i18nKeys("editor.observe.live_")`. A lint fails on `t(<identifier>)` in a file without a marker.
- **One public path class.** Every container is a file under `/static/<build>/i18n/<lang>.js` (the full dictionary, step 1; a script, see the addendum) or `/static/<build>/i18n/<lang>/<container>.js`. They are generated at start into the fast-static index of ADR-188 (`StaticIndex`), so there is no extra handler and no second `Cache-Control` class. The URL carries the build.
- **The generated bytes enter the build fingerprint.** `fingerprint()` (`web/static.py`) hashes only the static directories, but the dictionary comes from `i18n/locales/*.json`. Without this, a release that changes one translation keeps its `<build>` and the browser keeps the stale file for a year (`immutable`). The fingerprint is therefore computed after generation, over the generated bytes too. Test: change one locale string and `<build>` changes; change nothing and it is stable across two starts.
- The URL carries the language, and every localized cache key includes it; containers of other languages are never fetched.
- Loading: **amended by the addendum at the end of this ADR**: the dictionary is a classic script with `defer` in the head, not a file that `i18n.js` waits for with a top-level `await`. A container that fails to load is retried, then the page falls back to the full dictionary file, then to the raw key (today's documented behaviour), and a counter `i18n.misses` records it. (Only step 1, the full dictionary, is built; the containers are not.)
- **Node-type texts.** The localized texts of the kinds come from the keys `nodes.<kind>.label|caption|hint|ports.*|values.*|settings.*|options.*`, `nodes.menu.*` and `nodes.placeholders.*` (`graph/localize.py`). German has 1,072 such keys (110 KB raw, about 25 KB gzip); English has 2. No scanner can see them. The snapshot's kinds carry the English source text and stay language-independent (ADR-191). The localized texts come from a per-language `nodes` container, declared with `i18nKeys("nodes.")` and counted in the editor budget as the whole block. A client function `localizeKinds(kinds, dict)` mirrors `localize()` field by field. A parity test runs both over every kind for German and compares the output.
- **A raw key is never shown by design, and a test makes it so.** `tests/test_i18n_containers.py` asserts, for every language, page and chunk, that every literal key and prefix its closure uses is in `common` plus its container. The e2e crawl asserts `i18n.misses == 0`. A run-time miss is repaired by loading the owning container; that is the safety net, not the guarantee.
- Step 1 may ship alone: one fingerprinted file per language, the inline block removed. It takes 225 KB out of every HTML (board 387 to about 160 KB; gzip 74 to 56 KB).

#### 5.5 Early fetch and embedded data

- `static/js/loading/boot.js`, a classic script of about 1 KB in `<head>` after `theme.js` and after the binding check of ADR-194 (the order is tested), reads `page-manifest`. For each item with `"early": true` it reads the entry from `sessionStorage` synchronously and starts `fetch(url, {cache: "no-store", If-None-Match})` with exactly the headers `http.js` sends. The promise goes to `window.OpenArtifact.early`, and `http.js:send` takes it once. This generalises `prefetchGraph`, which is removed. Early fetches count against the connection budget. `<link rel="preload" as="fetch">` is not used for data: ADR-011 measured that it starts earlier and changes nothing, and its matching rules for headers are not under our control.
- Inline data: an item with `"inline": true` is rendered into `page-manifest.inline[url]` by the same service function the endpoint calls (a resolver table `ui/pages/resolvers.py`). At most 4 KB per item and 16 KB per page. Candidates: `/api/board/states` 0.8 KB, `labels` 1.4 KB, `sort` 1.2 KB, `/api/lanes` 1.4 KB. The stop switch (`/api/settings/stop`) is not inline data and never in the cache: the server renders the stop state into the HTML on every request (HTML is `no-store`, so it is fresh), the client never stores it in the data cache, and after load the client learns of changes from the event stream (ADR-192 5.4 and ADR-193). That removes about 6 of the 13 board requests from the six connections. A parity test per resolver: the inline JSON equals the API answer for the same database.
- Early fetch is never alone: it comes with lazy chunks (fewer modules), inline data (fewer requests) and the cap.

#### 5.6 The resource cache in the browser

`static/js/loading/resource-cache.js`. **The scope and the privacy rules are ADR-194's.** This section is the policy inside them: what is stored, how it is validated, how it is invalidated.

- Mechanism (ADR-194 option D): a memory map in front, write-through to `sessionStorage` under one prefix, borrowing and signals over one `BroadcastChannel`. IndexedDB and the Cache API are rejected: they stay on disk after the browser closes. A service worker is rejected (option C).
- Entries `{etag, storedAt, body, headers}` with a TTL of 8 h (never longer than the session), 256 KB per entry, 2 MB in all; wiped on logout, 401 and identity change.
- **Allowlist.** Only a URL that a manifest item marks `"cache": true` is stored. Credential and secret routers, token-bearing settings, authentication and every non-GET are in no manifest. `tests/test_cache_allowlist.py` fails when a cacheable URL belongs to those routers. Headers are an allowlist too: an entry keeps `x-total-count` only, and `http.js` hands the same header data to `onResponse` on a hit, a 304 and a 200, so list totals agree (unit test).
- The key includes the language. A language switch drops the entries that are not current for it before the page paints.
- **Validation.** The manifest renders the current etag of resources whose validator the server can state without building the body: the graph snapshot composite hash. An entry whose etag equals it is a hit with no request. For the board there is never a manifest etag (5.1): the entry is revalidated with `If-None-Match` against a body-hash ETag. With no etag in the manifest, an entry is stale-while-revalidate only where the YAML says `"stale": "ok"` (later list pages, not a first screen: a stale first paint followed by a change is a visible jump). Everything else revalidates before it paints. Never show an entry whose key (hash plus renderer or schema version) differs.
- **A global generation.** ADR-193 bumps it on every event gap. An entry stored under an older generation must revalidate before first use, shown or not.
- **After an own write.** A write response carries `X-Graph-Hash` (the new composite), set after the commit. It only lets the tab recognise its own `graph.snapshot` event. It never yields a 304: the next warm load revalidates with the old etag and reads one full snapshot.
- Dedup: identical GETs in flight share one promise (a page asks for `artifact-fields` six times today).
- Invalidation by events: `cache-tags.js` maps `event type -> tags`. A test over the `EVENT_TYPES` of `tasks/events.js` fails for an event that is neither mapped nor named in a "no cache effect" list. Events are a speed-up; correctness rests on validators and the generation.
- Other client state: the node clipboard, open board groups, last pipeline and dry-run card choice are session data in `sessionStorage` (ADR-194). Pure preferences stay in `localStorage`.
- Nothing before authentication: the sign-in page runs no manifest and prefetches nothing.
- Deltas are interface-ready: `get(url, {etag, since})` with a stub `applyDelta` that always asks for the full body (ADR-191 5.6).
- Counters (hits, 304s, misses, evictions, generation bumps) go to the debug log and a test hook; there is no endpoint.

#### 5.7 The progressive renderer: skeleton, fill, fade, no shift

`static/js/loading/skeleton.js` plus a few lines of CSS.

- Skeleton in its final size: the server renders the container and its count; `skeleton.mount(list, n, template)` clones the real row or card template `n = min(count, visible)` times. For a managed list the client count is the skeleton count, because `ManagementPage` measures its page size from the room and the server cannot know it.
- Fill: one clone of one template (`<template id="task-card-template">`) per item, filled by `textContent` and attributes. Build in a `DocumentFragment`; measure in a separate phase.
- Fade: opacity only, 120 ms, none under `prefers-reduced-motion`. No transform, no height change.
- **The board renders only what changed, once per frame.** Events are coalesced per frame (5.8). On resume `Board.load` skips a card whose **skip key** is equal. The key is **not** `updated_at` (a rule change, a state rename or a personal setting changes marks and previews with `updated_at` unchanged; the sweeper even keeps it). The key is the card's whole JSON plus a **board-context stamp**: the titles of the cards it references (`#n`, through `findByNumber`), the run and lock state, the lane style and `parts.marks`, and **what the foreign parts of `openartifact.board.card-parts` and `openartifact.board.card-actions` answer for the card** (a part may answer from its own state, so the board asks the functions of the foreign parts for every card of a batch, they are cheap by contract: the chips with text, tone, colour and title; the actions with icon and label, not the identity of their `run`; a part that throws answers nothing, as in the render). With no foreign part on the page nothing is asked and the key is the one without this stamp. Without the stamp a resume would skip card A after card 12 was renamed, and A would keep the old title. Tests: rename card 12, resume, and a card that mentions #12 is redrawn; a rule change, a state rename and a child move each redraw a card with unchanged `updated_at`; a foreign chip or button whose answer changed is redrawn on a resume (`tests/e2e/test_board_foreign_parts_resume.py`, `tests/js/card-foreign-parts.test.mjs`).
- Cards are inserted in chunks of at most 8 ms of work per frame, lane by lane, visible lane first. The lane-header fit reads all widths first and writes after.
- Zero shift is a test: `tests/e2e/test_layout_shift.py` records layout shifts from navigation to `aria-busy="false"` for each page and asserts 0, with a case for STOP on, missed notifications present and a startup finding present.

#### 5.8 The render scheduler: bursts per frame

`static/js/loading/frame-batcher.js`:

```js
createFrameBatcher({ flush(entries), raf = requestAnimationFrame, timer = setTimeout, budgetMs = 8, hiddenMs = 250, maxPending = 500, onOverflow })
  -> { push(key, value), remove(key), flushNow(), pending(), stop() }
```

Key-wise last-write-wins; `remove` stores a tombstone; one flush per frame (`board.batch(...)` sets the existing `batching` flag once and runs one `#refresh()` instead of one per event); time slicing past `budgetMs`; a timer fallback in hidden tabs; past `maxPending` the map is dropped and `onOverflow` marks the page stale. Tests with fake `raf` and timer cover last write wins, tombstone then create, create then delete in one frame, ordering, budget, overflow, hidden fallback and `stop`.

#### 5.9 The priority table per page

| Page | P0 | P1 | P2 | P3 |
|---|---|---|---|---|
| **Board** | HTML: sidebar, lanes with collapsed state and `visible_count`, strips `[id, number]`, STOP banner, missed indicator and findings at a fixed size. Inline: states, labels, sort, lane header, personal view. Early: the cards of the expanded lanes, `/api/tasks?body=preview&lanes=expanded`, one conditional request. Modules `board-core`; dictionary `common`, `board` | `dnd`, card keyboard, search, lane menu, `/api/runs`; titles of strip cards on intent | `artifact-dialog`, `execution-start`, `create-task`, `card-rules`, `archive-view`, `history-tab`, `comments-tab`, `workbench-view`, `fields-editor` on intent | shell extras, other areas' P1. Not the assistant |
| **Pipeline and action editor** | HTML frame; the snapshot (graph, used kinds, agent names, definitions' contracts), early and conditional on the composite hash; until snapshots land, `GET /api/{kind}s/{id}/contracts` replaces eight single contract calls; modules `canvas`, `graph-model`; dictionary `common`, `editor-core`, `nodes` | select, move, connect, reconnect (the server validates on drop), toolbar, undo | the palette: the static catalogue (ADR-192; 182 KB, on hover or focus of "+", never idle-prefetched) plus the small overlay; inspector, mapping, agents and providers lists | local validation, `dry-run`, guard attachments (a separate read), guards, versions, explorer |
| **Lists** (actions, pipelines, guards, agents, credentials, providers) | HTML frame, count and page size; first page of 12 to 24 rows from one request (`limit`, `offset`, `X-Total-Count`, tags and search applied before paging); skeleton of `min(total, page)` | pagination, row actions, search, tag filter | create or edit dialog, tag manager, versions | next page, other areas |
| **Executions list** | HTML, filters from the address, summary count; first page of 50 rows, early; the table does not wait for `loadParts` | keyset next page, row open, filter bar | retention dialog, bulk bar | other areas |
| **Flow page** | HTML frame; the frozen flow snapshot with its used kinds | live overlay, select a step | step details, trace, prompts | other steps' results |
| **Archive** | count and page size in the HTML; first page, server paged | filter bar, sort | card detail, restore | next pages |
| **Personal settings** | HTML with the tabs for this role; the General form from the server's own data | tab switch | the tab opened: Storage (its request only when its tab opens: none at load), limits, assistant, Runtimes | other tabs' code |

**Executions first request.** The early first-page request leaves at once only when the address holds no parameter outside the built-in filter set. Other distributions add filter names through the parts (`Filters.fromSearch(search, parts.params)`, `executions/page.js:44`, `filters.js:47`, `parts.js:58`); a request that leaves before the parts settle would miss them and the table would draw twice. In that case the request waits for `loadParts`. Both cases are tested; the table is never drawn twice.

**Personal settings.** The General form no longer waits for the storage status. The status is asked for once, and only when the Storage tab (or a component that shows it) needs it (ADR-192; measured gain 130 ms).

#### 5.10 Bundling: no build step

1. Cost, measured: about 410 ms transfer and 260 ms evaluation for 190 cold modules; ADR-188 took the per-file server cost from 2.5 to 1.07 ms. A closure of 60 to 115 modules costs a third to a half of that, with no tool.
2. On the real path bytes decide. At 150 KB/s the board's 447 KB gzip is 3.0 s, the 213 KB after the board cuts 1.4 s, the editor's 237 KB after its cuts 1.6 s. A bundle of the same modules costs the same; **only not shipping unused code saves bytes.**
3. A bundler breaks module identity for distributions (`ui/modules.py`, ADR-131).
4. A build step (toolchain in the Dockerfile and the dev loop, source maps, a cache story, a second `ModuleGraph` mode) buys no byte.
5. Not decided here: the code is densely commented. A crude comment and indentation strip takes the board closure from 446 to 272 KB gzip (an upper bound). It is decided after the lazy cuts, by measurement, as part of ADR-188's build-time sidecar generation (no bundling, no renaming, same URLs).

The numbers (modules, raw KB, HTML KB, requests before first content, import depth) live only in `tests/perf_budget.json`. Each pull request sets the budget to the number it reaches, and the budget is a failing test. Planned end budgets: board 60 modules, editor 70, board HTML about 120 KB raw, shell 10 modules and 31 KB. A budget a design cannot reach is raised only with the proof of 5.11.

#### 5.11 Budgets, the floor proof and what compression owns

Compression is [ADR-188](188-static-files-are-served-before-the-middleware-stack-precompressed.md)'s (`CompressResponses`, `GET` and `HEAD` only). This ADR's gzip numbers rest on it and are measured by counted wire budgets (page, gzip bytes divided by 150 KB/s, plus round trips times 0.04 s). HTML is `no-store` (ADR-194), so its bytes are paid on every navigation.

| Page | First visible: HTML plus CSS | Usable: JS, dictionary, data | Result |
|---|---|---|---|
| Board, warm | HTML 160 KB raw, about 30 KB gzip: 0.20 s + 0.04 | JS, dictionary, CSS from the HTTP cache; one conditional request for data (0.04 s) | about 0.3 s. **The 0.1 s warm target is not met on this path while the HTML is 30 KB gzip.** 0.1 s minus one round trip leaves about 9 KB gzip. The commitment is the HTML budget in the budget file, cut toward 9 KB gzip by more lazy chunks |
| Board, cold after a release | HTML 30 KB + CSS 25 KB gzip: 0.37 s + 0.08 | JS 213 KB gzip: 1.42 s; dictionary about 20 KB gzip: 0.13 s | first visible about 0.45 s (inside 0.5 s); usable about 2 s. To fit usable into 0.5 s the critical JS must be about 60 KB gzip, which needs the 60-module budget plus per-file URLs |
| Editor, cold | as above | JS 237 KB gzip: 1.58 s; snapshot a few KB to 30 KB gzip | visible inside 0.5 s; usable not until the critical set reaches 70 modules |

We accept to miss, and say so: warm 0.1 s on the tunnel until the HTML reaches the byte budget the arithmetic allows; cold usable 0.5 s until the critical JS reaches the end budget. Neither target is raised. Our own payloads, request counts and server work never justify raising a target.

#### 5.12 Dependencies

| Block | Depends on |
|---|---|
| Lazy edges in `ModuleGraph`, budget file | [ADR-189](189-performance-budgets-are-counted-not-timed.md) |
| Frame batcher | none |
| First chunk (assistant), dialog chunks | lazy edges |
| Dictionary step 1 | ADR-188 compression and the wire budgets |
| Board structure facts (`visible_count`, strips, role tabs) | none; no cache, no commit tap |
| Paged lists with a total | none |
| Batch contracts endpoint (bridge) | none; removed with the last client |
| Board render only what changed | none |
| Snapshots (ADR-191) | independent high-level review |
| Manifest, inline data, early fetch | structure facts, validators, the resource cache read side |
| Resource cache | validators, ADR-194 binding and tombstone |
| Plan, intents, idle prefetch | resource cache |
| Editor chunks | snapshots with kinds and agent names |
| Per-file content URLs (import map) | measurement after the lazy cuts; owner decides |
| One stream per browser (ADR-193) | frame batcher |

#### 5.13 Tests that guard it

- Static graph: the budget test of 5.3; the module counts and sizes of 5.10 against the budget file.
- i18n: containers cover every key (5.4); `i18n.misses == 0` in the crawl; the fingerprint changes with one locale string.
- Counted e2e: a warm board load makes exactly one conditional request for `cards` and no body download without `If-None-Match`; a warm editor load makes zero requests when the manifest hash equals the entry; total requests stay within the budget.
- Layout shift 0 for each page; the first-paint structure guard of ADR-011's update.
- Cache: allowlist, header parity (same `total` on hit, 304 and 200), language key, generation, own write, event-to-tag map.
- Board skip key (5.7); executions both cases (5.9); frame batcher unit tests (5.8).
- Resolver parity: inline JSON equals the API answer.

#### 5.14 The node kinds: a catalogue of the build and an overlay of the person

`GET /api/node-types` (182 KB, 29.7 KB gzip, 78 % of it the settings) was read on every open of an editor, a list of pipelines or actions and the flow page, although it is the same for everyone on one build. It stays as it is, byte for byte, and is no longer on the load path:

- **The catalogue** is a generated file per language, `/static/<build>/catalogue/node-types.<lang>.json` (`api/node_type_catalogue.py`, registered by `web/catalogue_assets.py`, the same registry and the same immutable class as the dictionary). It is made from the manifests and the language files at start, after the kinds of the distributions are activated, with the limits at their defaults. It folds into the build, so a changed manifest is a new build. It reads nothing from the database and nothing of the instance.
- **The overlay**, `GET /api/node-types/overlay` (private, no-store, one statement), is what depends on the instance or the person and nothing else: the arrangement of the window of a kind (`layout`, `layout_customised`, the key and `section` of each setting in the saved order), `unavailable`, and every field of a kind or of a setting that the limits stored now change (the length of a content text, the size of a value kept whole, the limits of the fields of an input list). The last is found by comparing the description under the limits in effect with the catalogue, not by a list of fields, so a limit a manifest names later is in the overlay without anyone remembering it. A field belongs to the overlay when in doubt.
- **The client** (`loadNodeTypes()` in `static/js/editor/node-types.js`) asks for both together, the catalogue from the HTTP cache after the first visit, and merges them (`mergeNodeTypes`); the merged value equals today's answer. The lists ask for the kinds and for their rows together.

The tests that guard it: the merge equals `/api/node-types` with an arranged window, other limits and an unavailable kind present, on the server and in a real browser; the catalogue is the same bytes under two database states and two instance settings and holds none of the overlay's fields; a catalogue under another build leaves as every generated file does; no editor or list asks for `/api/node-types`, and each asks for the overlay once.

### 6. Consequences

**Easier**

- A new page, tab or dialog is a YAML entry and a registry line; the budget test says at once whether a static import pulled it back.
- The board's HTML loses the 225 KB dictionary, the first requests are early or inline, the critical closure falls to about half, and structure no longer changes after first paint.
- One loader, one cache, one batcher, one renderer, each with node-only unit tests; pages stop re-implementing prefetch and resync by hand.
- Warm navigation needs no request for the editor's graph and one conditional request for the board and lists.

**Harder**

- A lazy facade means asynchronous first use: every opener handles a loading and an error state. The guard against a later static import is the registry test.
- The server must produce the manifest facts with the same functions as the API; every resolver has a parity test. The page YAML and the registry must agree; a start-time check makes disagreement a startup error.
- `sessionStorage` is synchronous and small. A response over the per-entry limit stays in memory only, and the cache degrades to memory and to "no cache", never to an error.
- A per-page dictionary means a page can ask for a key it has not loaded. The test and the safety net cover it, but the scanner is a regex; a key built in a way no pattern covers needs a marker.
- The board's warm load costs one round trip and a query. That is the price of a validator that cannot be wrong.

**Not decided / not built**

- Deltas for the board and the graph (interface-ready; full snapshots now). Graphs of 3,000 nodes: per-node hashes behind `applyDelta`.
- Per-file content URLs through an import map. `fingerprint()` is one hash for all static files, so a release re-downloads all modules. An import map rendered per page (about 200 entries, 6 KB gzip) would keep unchanged modules cached across releases. Optional, after measuring, owner decides.
- Comment stripping, HTTP/2 (not on the tunnel path), a service worker, a bundler.
- Idle prefetch ordered by learned visits (a comparator is a parameter; the order now is the sidebar's).
- Whether `navigator.locks` is available on the owner's paths. The first pull request records it.

## Addendum: the dictionary is a deferred classic script, and no module waits at its top level

**Date:** 2026-12-20. Amends 5.4 (loading) and the first version of step 1, which shipped in commit `c2b3a011` (`ff1bd749`): `static/js/i18n.js` fetched `/static/<build>/i18n/<lang>.json` and waited for it with a top-level `await`, "so `t` stays synchronous for every caller and no module runs before the texts are there".

**What was wrong.** `i18n.js` is imported by about 200 modules, and a page starts several entry scripts (`templates/base.html`: one `<script type="module">` per entry of `shell_scripts`, plus the page's own). That is the trigger of WebKit bug 242740 ("ReferenceError when multiple modules simultaneously import a module containing a top-level await", https://bugs.webkit.org/show_bug.cgi?id=242740, open since July 2022; Safari 27 is the first release that follows the specification, https://webkit.org/?p=18227). Safari 15 to 26, and so every browser on an iPhone or iPad with those versions, runs the later importers while the awaiting module has not finished. Expected there (from the bug, not observed here): constants built from `t()` when a module is imported (`LABELS` in `components/origin.js`, `NOT_EMPTY` in `tasks/lane-rules.js`) hold raw keys, and a call of `language()`, `languages()` or `tn()` (const exports declared below the `await`) throws a `ReferenceError` that stops the page's script. The browser tests run Chromium only, which follows the specification, so no test saw it.

**Decision.**

1. The dictionary of the page's language is one generated file per language under the build, cached for ever like today (the one immutable class of `/static`): `/static/<build>/i18n/<lang>.js`, a **classic script** that holds one assignment, `globalThis.__openartifactDictionary=JSON.parse('...')` (a JSON text parses faster than an object literal; the literal is single-quoted because JSON is full of double quotes, and backslash, quote, U+2028, U+2029 and `<` are escaped). The page head names it with `defer` before the module scripts (`templates/components/head_i18n.html`). Deferred classic scripts and module scripts run in document order after parsing, in every browser, so the dictionary is there before any module runs. Only `i18n.js` reads the property; it takes the language and the languages from the data block as before, and the messages from the property, synchronously.
2. **No module that another module imports waits at its top level.** `tests/test_module_top_level_await.py` reads the modules of `openartifact/static/js` and the module graph and fails for any module with a top-level `await` that another module imports. The entry modules of pages that end with `await runSlot(...)`, `await loadListParts(...)` and the like are imported by nobody and may wait; the test names each of them.
3. When the script did not load (the property is missing), the page shows the keys, as it did after two failed fetches, and `i18n.js` writes one `console.error` that names the missing file. There is no retry of the file any more: a script in the head is not fetched by a promise the module owns, and a retry would be a second request path next to the browser's own.
4. Under Node (the unit tests) `i18n.js` reads the English source file with `process.getBuiltinModule("node:fs")` (Node 22 and later; CI runs Node 22), so the module holds no `await` at its top level at all.
5. The JSON file `/static/<build>/i18n/<lang>.json` no longer exists. Its only reader was `i18n.js`; no document or distribution named the URL as an interface. The preload of it is gone: a script in the head is found by the preload scanner.

**Why not the alternatives.** A top-level `await` in a module with many importers is what breaks; keeping it and waiting for the dictionary somewhere else (a promise every caller awaits) would make `t` asynchronous for about 200 modules. Inlining the dictionary again would bring back 225 KB of HTML per page (this ADR, context). A script of `type="module"` for the dictionary would be a module with the same ordering problem as the others.

**Cost, measured** (`tests/test_perf_budget_wire.py`, English, gzip): the first HTML is 19 to 25 bytes smaller (a script tag instead of a preload link), the static closure of every page is 89 bytes larger (the script with its assignment against the bare JSON; ceilings `static.*` rise by 89), `i18n.js` is 33 raw bytes smaller (its header comment is shorter than it was, the code is shorter too). The file is cached for ever as before, and the page waits for nothing it did not wait for before: the modules were held back by the dictionary then, and are held back by the same file now.

**Proof.** Chromium follows the specification, so a browser test cannot show the Safari failure itself; `tests/e2e/test_dictionary_order.py` shows the structure: with the dictionary request held back, `i18n.js` settles (no module waits inside it), no module runs before the dictionary is let through, and after it every text a module builds at import (`origin.js`, `lane-rules.js`) is translated, in English and in German.
