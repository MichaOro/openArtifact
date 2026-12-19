# ADR-011: Board interactions — SSE-driven UI and Pointer-Events drag & drop

**Status:** Accepted  
**Date:** 2026-11-20  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-009](009-technology-summary.md) (real-time updates)  
**Amended by:** [ADR-036](036-ui-conventions-and-lane-settings.md), [ADR-090](090-lane-ids-and-names.md), [ADR-091](091-board-search.md), [ADR-092](092-reorder-the-lanes.md), [ADR-095](095-grouped-board-view.md), [ADR-188](188-static-files-are-served-before-the-middleware-stack-precompressed.md), [ADR-190](190-pages-load-by-priority-from-a-server-rendered-manifest.md), [ADR-191](191-graphs-and-the-board-are-read-from-snapshots-identified-by-content-hashes.md), [ADR-193](193-one-event-stream-per-browser-shared-by-its-tabs.md)  

## 1. Context

The board must support creating, deleting and moving cards (lane switch, including drag & drop),
and every change must show up in all open browser tabs. ADR-010 left two questions open: how
drag & drop works and how real-time updates are delivered.

## 2. Decisions

### 2.1 Real-time: Server-Sent Events, not WebSocket

- `GET /api/events` streams `task.created`, `task.updated`, `task.moved` (all three carry the full
  task) and `task.deleted` (`{"id": …}`). `PATCH /api/tasks/{id}` is a partial update: it publishes
  `task.moved` when only the lane changed, `task.updated` for any other change and nothing when
  nothing changed.
- Commands stay plain REST (`POST`, `PATCH`, `DELETE /api/tasks…`); the stream is one-way.
  SSE needs no extra protocol, passes proxies as ordinary HTTP and `EventSource` reconnects
  by itself. A WebSocket would only add a second command channel next to REST.
- An **in-process `EventBus`** fans events out to subscriber queues. Events are published only
  after the database commit, never for failed requests or no-ops.
- **No replay.** Events missed while disconnected are not stored. The client therefore reloads
  `GET /api/tasks` and reconciles on every (re)connect.
- A subscriber that stops reading (full queue) is dropped; the browser reconnects and resyncs.
- A comment heartbeat every 15 s keeps idle connections open. `uvicorn` runs with
  `--timeout-graceful-shutdown 3` so open streams cannot delay container shutdown.

### 2.2 The UI is event-driven and idempotent

All changes reach the board through two functions, `Board.upsert(task)` and `Board.remove(id)`,
whether they originate from the tab's own API response, an SSE event or an optimistic update.
Applying the same change twice is harmless, so the tab that caused a change and all other tabs
converge on the same state without special cases.

- Moves are **optimistic**: the card moves immediately, `PATCH` runs, and a failure restores the
  previous lane and shows an error (a `404` means "deleted elsewhere" and removes the card).
- Deleting asks for confirmation in a dialog (there is no undo); a `404` counts as success.
- **Editing:** clicking a card (or `Enter` on the focused card) opens the task dialog in edit mode,
  prefilled; saving sends only title/body. A click that ends a drag is swallowed so a drop never
  opens the editor. A `404` while saving means the task was deleted elsewhere; it is removed from
  the board. A half-typed *create* draft is parked while an edit is open and restored afterwards.

### 2.3 Drag & drop: Pointer Events (decides the open question of ADR-010)

- One code path for mouse, pen and touch; the drag visuals (ghost, faded placeholder, highlighted
  target lane) are fully under our control, which native HTML5 drag & drop does not offer on touch.
- Mouse/pen start after a few pixels of movement. **Touch: the card itself is the handle, there is
  no grip icon.** Users grab the card with the finger, they do not look for an anchor. Cards get
  `touch-action: pan-y`: a vertical swipe stays a native scroll of the lane, a **sideways swipe
  starts the drag at once** (cards move between lanes sideways), and a 250 ms press without
  movement also picks the card up. (A first long-press-only version looked broken on phones,
  because pressing and dragging immediately was read as a scroll; a visible grip was tried and
  dropped as undiscoverable.)
- Near the left/right board edge the board auto-scrolls (narrow layout); scroll snapping is
  switched off while dragging so it cannot fight the auto-scroll. Escape aborts.
- The controller only reports `(task, targetStatus)` and knows nothing about the API.
- **Keyboard alternative** (drag is pointer-only): focus a card, `Alt+←/→` moves it between lanes,
  `Delete` opens the delete dialog. Moves and deletions are announced in an `aria-live` region.

### 2.4 Ordering

Cards are ordered inside a lane by `tasks.position` (fractional, ascending; ties: newest first).
New cards start at the top. Dropping a card between two others stores the midpoint of their
positions, so only one row changes. `PATCH` takes `before_id` (place before that task, `null` = end
of the lane); a lane change without `before_id` lands at the top. When the gap between two
neighbours drops below 1e-6 the lane is renumbered and the server publishes `board.resync`, which
makes every client reload the list. While dragging, the original card moves live to its new place
(no extra indicator); Escape or a drop outside every lane restores it. Alt+↑/↓ reorders by keyboard.

### 2.5 Static asset caching

Assets are not fingerprinted. Without a cache policy browsers may reuse a stale script for a
while (heuristic freshness) and combine it with newer HTML, which breaks the UI after a
deployment. Static files are served with `Cache-Control: no-cache`, so every load revalidates via
ETag and normally costs a `304`.

### 2.6 Card navigation (task dialog)

The edit dialog has a right-hand rail, styled like the main navigation: collapsed (icon only) by
default, expandable to icon + label, state remembered in `localStorage`. It exists only for saved
tasks. **Fields** sit at the top (today: *Lane*, later e.g. stage and action of the artifact, in
the spirit of GitHub's project fields); **actions** (today: *Delete*) and the collapse toggle sit
at the bottom, the toggle in the same column as the item icons. On narrow screens the rail is a
fixed icon rail. Built from the reusable `CollapsibleNav` component.

Layout rules: icon left of the text (*icon | text*), the icon column sits right next to the form.
The form column keeps its width and **position** (`--form-w`); expanding the rail makes the card
grow **rightwards** (`--rail-w` is a registered, transitioned length; the panel is translated by
half the growth so its left edge stays put, limited so the right edge never leaves the viewport).
The labels fade in while the card widens. The toggle stays in the icon column, so the mouse can
stay where it is. On viewports too tight for the growth the card shifts left by just the missing
amount. The main sidebar follows the same
idea: its toggle is the first footer item, in the icon column, and does not move when the sidebar
expands or collapses.

### 2.7 Lane switch in the dialog, and lanes as configuration

- Clicking the lane chip under the dialog title ("In Backlog") unrolls the other lanes as coloured
  chips in a row *inside* the header; the form slides down to make room (no popup, so no edge to
  fade). The chip deliberately has no icon or caret (an easter egg). The Lane field of the rail uses a regular menu. The
  rail's *Lane* field opens the same menu. In edit mode the task moves immediately (optimistic,
  like drag & drop); in create mode the chip only changes the target lane.
- The menu (`LanePicker`) only receives `{status, title}` pairs. The board reads the lanes from
  the DOM, and the page renders them from the `lanes` table (`openartifact/tasks/lanes.py`); lanes are
  user-defined, see the update "lanes are rows" below.

### 2.8 Responsive layout

- The page is exactly one viewport tall; each lane scrolls internally.
- **Narrow** (≤ 960 px): lanes form a horizontal snap-scrolling board, the next lane peeks in.
- **Narrow landscape** (height ≤ 500 px): compact header, sidebar and lanes.
- **Main sidebar on narrow screens** (≤ 640 px wide, or ≤ 500 px high and ≤ 960 px wide): it always
  starts collapsed and collapses when the viewport becomes narrow. Expanding it there is temporary
  and not stored, so the desktop preference survives. An expanded sidebar **overlays** the board
  instead of taking width from the lanes; tapping outside or Escape closes it.

### 2.9 Lane colours

Tokens `--lane-hue-1 … --lane-hue-8` (own values per theme, in `tokens.css`). Lane N always uses hue
N (violet, amber, green, blue, pink, teal, orange, slate), cycling after eight. An element with
`data-lane-hue="N"` receives `--lane-color`; used for the lane dot, counter, lane chip and chips.

### 2.10 Parent / child artifacts

`tasks.parent_id` (migration 0005): an artifact has at most one parent and can be the parent of any
number of artifacts, which can in turn be parents (a tree). The rail's *Parent* field opens a picker
(*No parent* plus every artifact that is not the task itself or one of its descendants); the card
shows *Parent: …* and the number of sub-artifacts. The server rejects cycles with 422. Deleting a
parent **detaches** its children instead of deleting them (the delete dialog says so) and publishes
`board.resync`. The relation is a database foreign key since migration 0007 (§2.12); the repository
adds what SQL cannot express (cycle check). Moving a parent to another
lane does not move its children.

### 2.11 Artifact numbers and `#` references

`tasks.number` (migration 0006): every artifact gets a sequential number (#1, #2 …), unique and
**never reused**: it comes from a counter table (`task_number_seq`), not from `max(number)+1`, so
a `#12` written into another artifact never silently changes its meaning after a delete. Existing
artifacts were numbered oldest first. The number is read-only in the API (PATCH with `number` is a
422) and shown quietly (muted, small) left of the close button of the edit dialog.

In the body field, typing `#` (at the start or after whitespace) opens a small menu with the other
artifacts of the board (`ReferencePicker`); digits or title text filter it, Enter/Tab inserts
`#<number>`, Escape closes only the menu. Parent fields still show the **title**, not the number.

**Read and edit mode.** An existing artifact opens read-only (title, body, rail); *Edit* switches
the same dialog to the form, *Save* returns to the read view, *Cancel* discards. In the read view
`#12` is a link to that artifact (followed inside the dialog, with a *Back* button); a number that
does not exist is shown struck through. References are resolved when displaying, not validated on
save: a body may legitimately contain text like `#5` or `C#3`, and an artifact referenced later may
not exist yet. Rendering uses DOM nodes, never `innerHTML`.

### 2.12 Foreign key on `parent_id`

Migration 0007 rebuilds `tasks` (SQLite needs that for a new constraint) with
`parent_id REFERENCES tasks(id) ON DELETE SET NULL`; dangling references are cleared first. Every
connection enables `PRAGMA foreign_keys=ON`. The repository still rejects unknown parents and
cycles (the database cannot express acyclicity) and still detaches children explicitly so it can
report how many were affected; the constraint guarantees integrity for any other writer, and
queries or dashboards can rely on the relation.

## 3. Consequences

- **Easier:** consistent multi-tab behaviour with little code; no polling; no client framework.
- **Limitation:** the bus is process-local. With several worker processes a client would only see
  events published by its own worker. The container runs a single `uvicorn` process; scaling out
  needs a shared broker (e.g. Redis pub/sub) behind the same `EventBus` interface.
- **Limitation:** an event stream holds one connection per open tab.
- **Risk:** hand-written drag & drop needs browser/device testing (touch behaviour differs per
  OS). The behaviour is covered by Playwright browser tests (`apps/backend/tests/e2e/`, CI job `e2e`), including touch gestures via the DevTools protocol.

## Update (2026-11-22): the full event list

`GET /api/events` carries more than the `task.*` events of §2.1: `task.created`, `task.updated`, `task.moved`,
`task.deleted`, `run.updated` (a run, same schema as the REST run), `execution.updated` (`task_id` and the summary of
an execution, when it starts and when its status changes), `execution.deleted` (`task_id` and `id`) and
`board.resync` (the client should reload). The pages of the execution history use them ([ADR-025](025-execution-history-and-retention.md), [ADR-028](028-global-executions-page-and-keyset-paging.md)). The
board's keyboard operation and the known limits of the editor are in [ADR-030](030-accessibility-scope.md).


## Update (2026-11-22): lane titles are renamable (superseded by "lanes are rows" below)

The three lanes stay fixed (`backlog`, `in_progress`, `done`, the codes the API and MCP use); their **titles** can be changed by the
user. The table `lane_titles` (migration 0027) holds only the overrides, `BOARD_LANES` supplies the defaults and a lane without a row
shows its default. `GET /api/lanes` and `PUT /api/lanes/{status}` (mirrored on `/api/v1/lanes`, MCP tool `list_lanes`) read and change
them: titles are trimmed, 1 to 40 characters, free of control characters and unique among the lanes ignoring case (422 otherwise);
`null`, empty or the default text restores the default. A rename publishes `board.lanes` (`{"lanes": [...]}`); the other tabs update
headers, labels and an open dialog without a reload. Like every event it is not replayed, so the page reads `GET /api/lanes` again on
every (re)connect. The page renders the effective lanes on the server and the board JavaScript still reads the titles from the DOM. The
pencil in the lane header opens a one-field `FormDialog` with "Reset to default". The sidebar entry that was called Projects is called
**Board**.

## Update (2026-11-22): lanes are rows

The planned `lanes` table is implemented (migration 0030). A lane has a `key` (primary key, at most 32 characters, generated from the first
title as `[a-z][a-z0-9_]{0,31}` with a numeric suffix when taken, never changed: the three existing lanes keep `backlog`, `in_progress`,
`done`), a `title` (1 to 40 characters, unique ignoring case) and a `position`. `tasks.status` holds the key and references it (foreign key,
`ON DELETE RESTRICT`) instead of the `CHECK` constraint of migration 0003, so the database itself refuses an artifact in a lane that does
not exist and the deletion of a lane that still holds artifacts; the service turns that integrity error into `409` (a lane deleted while an
artifact moves in). `lane_titles` and `BOARD_LANES` are gone, and so is "reset to default".

Rules (`tasks/lanes.py`): at most 12 lanes, at least one; a new lane is appended; a lane can be deleted only when it holds no artifacts
(`409`, "A lane can only be deleted when it contains no artifacts.") and not as the last lane; titles are trimmed, free of control
characters and unique ignoring case (`422`). A new artifact without a lane goes to the first lane; an unknown key is `422` and lists the valid ones.
`GET/POST /api/lanes`, `PUT/DELETE /api/lanes/{status}` (mirrored on `/api/v1/lanes`; MCP `list_lanes` stays read only) answer the lane list
(`status`, `key`, `title`, `position`, `hue`, `artifact_count`, `deletable`); every change publishes `board.lanes`. A lane change never moves
an artifact, so no `task.*` event or resync follows.

The page renders the lanes from the table with the `lane()` macro and once more, empty, into `<template id="lane-template">`; `Board.setLanes`
clones that template for a lane that appears and removes one that disappears, so lanes come and go without a reload (drag and drop, the lane
picker and the dialog chips read the lanes from the board). Each lane header has the name (click to rename in place, `InlineName`, the same
component as the graph editor), the count, the plus and a menu button (`ActionMenu`: Rename, Settings, Delete; Delete is red and greyed out and explains why
while the lane holds artifacts). "Add lane" opens the shared `FormDialog`. With more than three lanes the board
scrolls sideways (lane width at least 17rem). Hues cycle by position (8 hues).

## Update (2026-11-22): lane settings and where "Add lane" sits

"Add lane" moved out of the page header into an `action-row` at the top right of the board (purple, like the other creating
buttons); the header keeps only the title, the theme toggle and sign out. The lane menu gained **Settings** (between Rename and
Delete): a dialog for how the lane draws its cards. First setting: `lanes.style` `normal` | `finished` (migration 0032;
`PUT /api/lanes/{status}` takes `title` and/or `style`; `LaneRead.style`); a finished lane gets `lane--finished` and its
cards show struck-through, muted titles. Details: [ADR-036](036-ui-conventions-and-lane-settings.md).


## Update (2026-12-06): the start of the board asks once

The board's start (`tasks/start-model.js`, wired in `tasks/main.js`) sends the requests that do not depend on each other at the same time: the
personal settings, the states, the labels, the sort rules and the cards. The answers are applied in the old order once the slots of the page are
planned (view, states, labels, sort rules), and the cards are drawn last, so no card is drawn before the sort rule is known. A request that fails
is left out as before (the classic view, no states), and a failing list of cards is shown by the board with its retry.

The stream is connected before the start asks, and its **first** open does not load the cards, states, labels and sort rules again (the list of
cards is the largest answer of the page): only what the start could not read, now or later, is read once more. Every later open is a reconnect and
resyncs as before, because events of the gap are not replayed. The two are no longer one request: an event that the server publishes between the
moment it answers the start's request for the cards and the moment the stream is subscribed would not reach the page until the next resync
(any `board.resync`, a reconnect, a reload). The stream is opened first so that this window stays a matter of milliseconds; it is not closed by a
check.

## Update (2026-12-06): static files are cached for ever under a URL with the build

Section 2.5 (revalidation on every load) cost one request per file on every page view: the board and the editors load about 170 modules,
and behind a gateway each request is a round trip. The files are now fingerprinted by their URL instead.

- **The build.** `fingerprint()` (`web/static.py`) hashes the relative path and the content of every file of every static directory (the
  core's and those of the distributions) once, when the application is built: `v` and twelve hex digits. A change in any served file
  changes the build. It reads about 3 MB in 345 files and takes about 25 ms at the start (measured); when a directory or a file cannot be read the build
  is made from the application's version instead (it then changes with a release, as stale-proof as a deployment is).
- **The URL.** `static_url(path)` (`StaticUrls`) makes `/static/<build>/js/main.js`. The templates, the URLs the slots of the shell name
  (`/static/...`, `ShellAsset`, the stylesheets of components) and the modules in the manifest of the page regions all go through it, so a
  module of a distribution and the page's own scripts import the same files. The relative imports of the scripts resolve under the prefix;
  no script names `/static/` itself.
- **The headers.** Under the build of the running application a file is answered with `Cache-Control: public, max-age=31536000, immutable`.
  The plain URL `/static/js/main.js` keeps working with `no-cache` and the ETag (bookmarks, a distribution that names a file by hand).
  The build in a URL is a cache key only: another build (a page of the build before, still open) is served the current file with
  `no-cache`, never stored for ever; the rest of the path is looked up as before, so a build cannot lead out of the static directories.
- **Development.** With `OPENARTIFACT_DEBUG` the versioned URL is revalidated too: the build is read at the start, and a file edited
  afterwards must show on the next reload.
- **Unchanged.** The access gate and the header policy treat `/static/<build>/...` like `/static/...` (the prefix is the same); the
  application does not support a path prefix behind a proxy, so none is added; there is no web manifest or service worker.

## Update (2026-12-06): compression and protocol are the gateway's

*Amended by [ADR-188](188-static-files-are-served-before-the-middleware-stack-precompressed.md) (2026-12-19): the proxy no longer alone compresses: the application gzips HTML, JSON and the fingerprinted static files itself; HTTP/2 stays the proxy's.*

The application does not compress its answers and does not speak HTTP/2; the reverse proxy in front of it does both, and the
[reverse proxy guide](../../guides/reverse-proxy.md) says how (nginx, Caddy, Traefik; measured with nginx). The reasons:

- A first visit loads about 200 files. Over HTTP/1.1 the browser asks for six at a time, so the wait is the round trip of the network, not the size
  of the files; with an added 40 ms per request, HTTP/2 halved the first load of the board and the editors (about 1.9 s to 0.9 s) and compression alone
  did not change it. On a 10 Mbit/s link compression gained about as much as HTTP/2, and the two together took the first load from 2.4 to 2.9 s to about
  1.45 s. Without latency on the loopback nothing changed. The application cannot give the first, and the proxy that gives it compresses at no extra
  cost.
- A middleware in the application would compress a second time behind a proxy that does it, spend processor time of the one process that also runs the board,
  and has to keep `text/event-stream` (the board's stream and an answer of the MCP server that is a stream) out of it; a proxy already knows the client's `Accept-Encoding` and
  the list of types.
- Sizes (kilobytes, raw / gzip / brotli): the board's first load 1919 / 556 / 520, of which the page itself 302 / 58 / 52 and the card list with the preview
  191 / 38 / 35. The page is the largest single answer; it is not reduced here.

What the application does for a proxy: the versioned static URLs are `immutable`, every other answer revalidates, the event stream carries
`X-Accel-Buffering: no`, and no header is added that would stop a proxy from compressing (there is no `Content-Encoding` or `Vary` of its own: the proxy sets
`Vary: Accept-Encoding`). A deployment without a proxy works as before, only slower on a slow link.

## Update (2026-12-06): the page is there before its scripts are

A first visit drew the header, the lanes and the editor frame from the server's HTML at once (about 0.4 s with 40 ms per request), and then waited
for about 160 modules and the first API request (about 1.3 s) before a card or a node appeared. What changed is what that wait looks like and
how long the modules take to arrive.

- **The board is busy, not empty.** The server renders the lanes with their titles and counts, as before. A lane whose count is above zero now
  also holds up to three quiet placeholder cards (`lane__loading`, `aria-hidden`; the pulse is off under `prefers-reduced-motion`), and the lane's
  "No artifacts yet" is not shown for it: it would say something untrue while the cards are on their way. The board is `aria-busy="true"`.
  `Board.load` removes the placeholders and the attribute when the first answer of the cards has been drawn or has failed (the alert then offers
  the retry). A lane with no cards shows its empty text at once, because it is true. A browser without scripts links `css/board-static.css`
  from a `<noscript>`: no placeholders, the lanes as they were. The editor frame and toolbar are server-made already; the editor is
  `aria-busy` until its graph is drawn (`editor/editor-main.js`).
- **The modules are named in the page.** `base.html` emits `<link rel="modulepreload">` for the entry module of the page (`{% set entry_module %}`
  in the page template, also used for its script tag) and the shell's scripts, and for everything they import statically (`ModuleGraph`,
  `web/static.py`, read from the `import`/`export ... from` lines of the files; an import that names no file is left out, a literal `import()` is
  not listed because it is not needed for the first screen). The links come after the stylesheets and the theme script, so the first paint is not
  asked later than before. Measured (harness in the scratchpad, HTTP/2 through a local proxy, the database of a real board with 120 cards): cold
  start at 100 ms per request 1262 to 903 ms (board), 1171 to 742 ms (action editor); at 40 ms 995 to 914 and 824 to 676 ms; no gain on a
  loopback connection with HTTP/1.1 and six connections, where the number of requests, not their discovery, sets the time.
- **Tried and dropped.** `content-visibility: auto` on the cards: the frame after drawing 120 cards took the same time (69 ms against 70 ms), so the
  cost is not layout of off-screen cards; it would only have risked drag and drop and scroll positions. A `preload` of the first API request
  (the card list, the graph) started the request 500 ms earlier and asked once, but the first drawing waits for the modules, not for the data:
  no change in the time until the cards were drawn, so the page keeps asking for it when its script runs.
- **A tab in the background lets go of the stream.** A browser keeps six connections per host across all tabs (HTTP/1.1), and every open page held
  one `EventSource`: with five or more tabs open, every other request of a page waited in the queue for a free connection, and a page took
  20 to 70 seconds to load with almost no load on the server (measured: five long-lived connections, requests queued about 53 s).
  `tasks/events.js` now closes the shared stream of a tab that has been hidden (`document.visibilityState`) for 15 seconds
  (`HIDDEN_GRACE_MS` in `tasks/events-pause-model.js`, the decision, tested without a browser) and opens it again when the tab is shown, also for
  a page that was opened in a hidden tab. The callers stay registered; on the new connection each one hears `onOpen` and resyncs from the REST
  API as after any reconnect, and none hears `onClosed`. What a paused tab would miss: the live token number of the assistant window (its
  transcript is read again), the toasts of `notification.sent` (a hidden tab shows no operating-system notification, and a toast stands for
  at most a minute, so it would not be seen there) and, for a watched card, the kept notice: with every tab paused no page is connected, so the
  server keeps it (ADR-149) and the notification module reads it again when the stream is back. The pages that cannot resync on a new
  connection (the graph editors and the agent editor, which only react to events) pass `keepOpen` and hold the stream while hidden; a stream the
  server refused is not opened again by showing the tab. A custom URL is not changed. The server releases a stream in the `finally` of
  `event_stream`, so a closed stream leaves nothing behind. Headless browsers report every page as visible: the browser test sets the visibility
  as the browser reports it.

## Update (2026-12-19): what the server knows is rendered, not drawn after the script

Structure that the server knows at render time must not appear or change when the page's script has run (the performance initiative, owner's decision).
The measured cases: the *Runtimes* tab of Settings > Personal popped in after a request, and the lanes of the board were drawn at full width and then
narrowed when `board.js` found them collapsed.

- **Role.** `security.is_operator()` is the one rule behind `require_operator` and behind the page: the template context has `is_operator`, and the Runtimes
  tab is drawn visible for the operator and `hidden` for a managed token. The status (`GET /api/settings/runtimes`) is read when the tab is first shown
  (`Tabs.whenShown`), not at page open, and again on a reconnect of the event stream only if it was read before. An answer 403 (a role the page did not know)
  still hides the tab and opens General.
- **Lanes.** The widths are CSS (`.board` is a flex row; `.lane--collapsed` has `--lane-collapsed-width`, the others share the rest; see ADR-115). `lane.html`
  also draws the strip, `aria-expanded`, the expand label and `inert` of a collapsed lane, as `board.js` `#applyCollapse` does later (which stays as the reconciliation).
- **Lane headers.** The elements a header shows come from the lane-header settings and the sort rules, both known when the page is rendered
  (`tasks/lane_paint.py`): `lane.html` draws `hidden` accordingly and the lane carries `data-lane-shown` and `data-lane-sorted`, from which `LaneHeader`
  starts (`renderedState`). The one thing the browser still decides is the fold popup (`data-lane-header="fold"`), because it depends on the measured width.
- **Navigation.** The collapsed or expanded state is the browser's own (the storage key `openartifact-sidebar`), applied to `<html>` by `theme.js` before the body;
  `nav-section.js`, parsed after the toggle, now also sets the toggle's `aria-expanded` and label for a collapsed sidebar.
- **Guard.** `tests/e2e/test_first_paint_structure.py` holds back the page's modules, records the structure (navigation, settings tabs, lane classes, boxes
  and header layout), lets the modules run until the page is ready (`aria-busy="false"`) and asserts that the record is the same. No clock is used.
