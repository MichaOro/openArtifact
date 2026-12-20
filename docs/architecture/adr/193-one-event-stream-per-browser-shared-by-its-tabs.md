# ADR-193: One event stream per browser, shared by its tabs

**Status:** Accepted  
**Date:** 2026-12-19  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-011](011-board-interactions-sse-and-pointer-dnd.md) (the update "A tab in the background lets go of the stream": the stream is held by one tab for the whole browser, and the pause is decided for all tabs together)  
**Amended by:** —  
**Relates to:** [ADR-094](094-one-process-per-data-directory-lock.md) (one process per data directory: one bus, one id sequence), [ADR-190](190-pages-load-by-priority-from-a-server-rendered-manifest.md) (the resource cache is invalidated by these events), [ADR-191](191-graphs-and-the-board-are-read-from-snapshots-identified-by-content-hashes.md) (`graph.snapshot` and `X-Graph-Hash`), [ADR-194](194-data-in-the-browser-never-outlives-the-login-session.md) (the wipe signal and the `oa-session` channel), [ADR-149](149-watching-a-card-keeps-what-was-missed-on-it.md) (missed notifications are kept by the server while no page is connected), [ADR-189](189-performance-budgets-are-counted-not-timed.md) (counted budgets)  
**Implemented in:** not yet. Implementation follows in separate pull requests. Planned: `static/js/events/*`, the facade `static/js/tasks/events.js` (kept), one frame in `openartifact_core/events.py`, `openartifact/api/session_check.py`, `SessionService.usable`  
**Affected chapters:** the arc42 chapters 06 (the live update), 10 ("Real-time updates") and 11 are updated with the implementation  

### 1. Title

How many event streams does one browser hold, who holds it, and how does a tab that was away catch up without reloading everything?

### 2. Context

Facts of the code:

- **One `EventSource` per page, not per browser.** `connectEvents` joins a hub per page (`static/js/tasks/events.js`); `attach()` creates the `EventSource`. The shell (`stop-state`, `notifications`, `system-overlay`) and the page share it. Nothing is shared across tabs: no `BroadcastChannel`, `SharedWorker`, `storage` event or Web Lock exists in `static/js`.
- **HTTP/1.1, six connections per origin for the whole browser** (ADR-011; uvicorn serves directly). Every tab with a stream takes one. ADR-011 measured 20 to 70 s page loads with five held connections.
- **The server bounds the streams.** `EventBus(max_queue=100, max_subscribers=50)`; `GET /api/events` answers `503 Too many open event streams` when full (`api/events.py:99`). A subscriber whose queue is full is dropped and must reconnect (`openartifact_core/events.py:226`).
- **The pause.** `createStreamPause` (`tasks/events-pause-model.js`) closes a stream after the tab was hidden for `HIDDEN_GRACE_MS = 15_000` unless a listener has `keepOpen`. The editors pass `keepOpen` because they cannot resync on a new connection: an editor tab never lets go.
- **A reconnect is a full resync.** Every `onOpen` reloads from the REST API, the first one too (`tasks/main.js`: lanes, header, fields, runs, and after a pause the whole card list, states, labels and sort).
- **The wire already has ids and nothing uses them.** Every event is encoded `id: <n>\nevent: <type>\ndata: <json>` (`events.py:165`). The counter is the bus's `_next_id`: one sequence per process, one process per data directory. The server sends `retry: 3000` (`events.py:251`) and ignores `Last-Event-ID`. Ids exist; replay does not.
- **The only server state that survives a gap** is what the REST API holds. Notification events are not stored (ADR-149).

The owner's decision: the tabs of one browser share one event connection, a leader tab plus `BroadcastChannel`; this also frees HTTP/1.1 connections.

### 3. Decision Drivers

- One held connection per browser, however many tabs; the other five stay for requests.
- A tab that comes back must be correct without a burst of requests when nothing happened.
- No lost leader: a closed, crashed, frozen or discarded tab must not stop updates for the others.
- Works where `navigator.locks` does not exist (a LAN address over plain `http://` is no secure context). No regression there.
- Keep `connectEvents({onEvent, onOpen, onClosed, keepOpen})` and `EVENT_TYPES` in `tasks/events.js`: 16 callers and `tests/test_event_contract.py` (which reads that file statically) depend on them.
- Pure decision models, testable with `node:test` and no browser.
- **Correctness does not rest on events.** A write that publishes no event (a pure node move today) must still converge: the skip of a resync is bounded in time, and a gap invalidates every cache entry.
- No leader presence tracking and no lock steal until an e2e test shows a stuck leader.

### 4. Considered Options

- **A. A leader tab (Web Locks) fans out through `BroadcastChannel` (chosen).** One tab holds the lock `oa-events-leader` and the `EventSource`, and posts every event on a channel. When the holder closes, crashes or is discarded, the browser releases the lock and the next queued tab leads.
- **B. A `SharedWorker`.** Rejected: weak support (none on Android Chrome for a long time, Safari late), no failover if it is killed, no module identity of the page (it needs its own copy of `events.js`), poorer dev tools.
- **C. Reduce the cost per tab, keep one stream per tab.** Drop `keepOpen`, shorten the grace to 3 to 5 s. It helps, but N visible tabs still hold N connections, count against the server's 50, and do N identical resyncs.
- **D. HTTP/2.** Decided out in ADR-188: browsers do not speak h2c and the tunnel has no TLS.

### 5. Decision

#### 5.1 One stream per browser: the leader

- **Election** (`static/js/events/leader.js`): `navigator.locks.request("oa-events-leader", { mode: "exclusive" }, holder)`. `holder` runs while the tab leads and settles when the tab leaves (`pagehide`) or is told to hand over. Every tab requests the lock at start; the browser queues the rest. The browser releases a lock when the tab closes, crashes or is discarded, so there is no heartbeat on the happy path.
- **The leader owns the transport** (`events/stream-transport.js`): today's `EventSource` with the same `EVENT_TYPES`, parsing and listener isolation. It hears its own events through the same fan-out code as the followers: one code path.
- **The fan-out.** `events/channel.js` is the **one owner of the `oa-events` channel** and is used by the event transport only. `oa-session` belongs to `session-bus.js` (ADR-194). The binding check is shared between them, not copied. Messages are plain objects with `v: 1`. **Every message carries `b`, the sender's session binding** (ADR-194 5.3). A receiver compares it with its own and **ignores a mismatch**, so a frozen tab of the previous identity that wakes before it processed a wipe can neither answer a `who` nor paint an event for another identity. Test: two bindings on one channel, each ignores the other.

| Message | From | Content |
|---|---|---|
| `ev` | leader | `{id, type, data}`, once per event, in order |
| `open` | leader | `{epoch, last, at}`: the stream is open (the hello of 5.3). The leader is built before the hello, so until the hello exists it posts `open {at}` only and followers treat it as `gap: unknown` |
| `closed` | leader | the stream was refused (401 and the like): every tab runs `onClosed` as today |
| `who` | a joining tab | asks for the state |
| `state` | leader | `{open, epoch, last}` as the answer to `who` |
| `vis` | any tab | `{tab, hidden, keepOpen}` on change (5.4) |
| `wake` | a visible tab | asks the leader to open a paused stream |

- **Listener side.** Each tab keeps today's listener set; `connectEvents` registers into it unchanged. A late joiner hears `onOpen` at once if the leader's `state` says open.
- **Where the cache hook sits.** In every tab, on every `ev` of a matching binding, before the listeners: `cache.invalidate(tagsOf(type))` (ADR-190). A `graph.snapshot` event whose hash equals the `X-Graph-Hash` composite that the tab's own write returned is recognised as its own and triggers no refetch. The header does nothing else: it never yields a `304`. A lane write event invalidates the `cards` tag as well. So each tab's memory layer is right even if the tab is hidden.

#### 5.2 Failover

- **Normal.** The leader closes: the browser releases the lock, the next requester's `holder` runs, opens a stream, hears the hello and posts `open`. Followers compare (5.3) and resync or not.
- **A leader that cannot run** (frozen, a hidden tab under heavy throttling, discarded without releasing in time). A visible follower that sent `wake` or `who` and got no answer in 1,500 ms asks again; if still nothing, it **opens its own per-tab stream** with today's pause model and leaves the lock queue alone. **There is no lock steal and no presence tracking** (`navigator.locks.query`, per-tab shared locks). The cost is a temporary second stream for one browser, which the server bounds. Both are added only if an e2e test shows a stuck leader this fallback does not cure. A visible follower also pings (`who`) when no `ev` or `open` arrived for 45 s while the stream should be open.
- **Preference.** The leader is whoever got the lock first. A visible tab does not take it from a healthy hidden leader: that would cost a reconnect and a resync for nothing. Whether a browser freezes or discards a hidden tab that holds a lock is version dependent, so the design relies on the per-tab fallback, not on an exemption. An e2e test with a real second page covers close and crash, one case each; the unit test of `leader.js` injects the clock.
- **No second stream during a switch.** The old leader closes its source before its `holder` returns.
- **`navigator.locks` missing** (insecure context, old browser): `selectTransport(env)` (`events/transport-select-model.js`, pure) returns today's per-tab hub with its pause model unchanged. A page never mixes modes; the choice is made once at start.

#### 5.3 Resync after a pause: ids and hashes, not a reload

The cost to remove is the burst on `onOpen`. Two levels, cheapest first:

1. **Nothing happened: zero requests.** On a stream's first frame the server sends a `stream.open` event `{"epoch": "<random per process>", "last": <last id published>}` (one frame added to `event_stream`, after `retry: 3000`; ids are per process, so the epoch says whether they are comparable). Each tab remembers the last id it saw. `events/resync-model.js` decides: `epoch` equal and `last == lastSeen` means **no gap**, **but only if the tab was hidden for less than `MAX_SKIP_MS = 60 s`** (the number lives in the budget file). Then every tab answers `onOpen({gap: "none"})` and makes no request. Above that bound the tab does the conditional GETs of level 2 even with `gap: none`, because an event may never have been published for a change (`execution_seq`, activity and `definition.changed` fire only for logged fields), and a resync today repairs exactly those. A tab that was reloaded has no `lastSeen` and does its normal first load.
2. **Something happened: revalidate, not reload.** `gap: "unknown"` (another epoch, or `last > lastSeen`): **the gap bumps the global cache generation** (ADR-190 5.6), so every cached entry, shown or not, must revalidate before first use, and no entry of an older generation is painted first. The page revalidates through the resource cache: one conditional GET per cached resource it shows (a `304` costs a header). A changed resource arrives as a body, or as a delta when the server offers one. A page with no cached resource does what it does today.
   **The board's `onOpen` revalidates `cards` and `lanes` with conditional GETs on the body-hash validator** (ADR-190 5.1). A `304` is a no-change answer. The board never skips on a vouching etag, because it has none. The board's `onOpen` becomes `if (gap === "none") return;` plus `cache.revalidate(["cards", "lanes", ...])`, and drops the four redundant first-connect requests.

**The convergence test.** `tests/e2e/test_resync_no_event.py` changes a card through a path that publishes nothing (a direct database write in the test), keeps a second tab hidden for longer than `MAX_SKIP_MS` (the model takes an injected clock, no real wait), wakes it, and asserts that it shows the changed card after one conditional request. A second case with a gap asserts the generation bump.

`onOpen(info)` keeps its name and gains an argument. Callers that ignore it behave as today (a full resync), so the callers move one by one.

- **Why not replay.** A ring buffer of the last N events and `Last-Event-ID` is the obvious next step and is **interface-ready**: the hello carries `"replay": false` today, and a server that can replay sends the missed events right after the hello. It is not built: events are not stored (ADR-149), the buffer would not survive a restart, and revalidation is already kilobytes.
- **A slow subscriber** is dropped by the server; the leader's stream ends, the browser's retry reconnects after 3 s, the hello shows a gap, the tabs revalidate. Unchanged in effect, now once per browser.

#### 5.4 Hidden tabs and the end of a session

- **One pause for the browser.** Each tab posts `vis {tab, hidden, keepOpen}` when its visibility changes, and as the answer to `who`. The leader keeps the map; a tab that leaves is removed by `pagehide`. **A crashed tab is not detected:** its last `vis` stays. A crashed visible tab keeps the stream open (it errs toward open, bounded by the server's cap and the leader's own `pagehide`); a crashed hidden tab counts as hidden. `events/presence-model.js` (pure) closes the stream when **every** known tab has been hidden for `HIDDEN_GRACE_MS` and none has `keepOpen`: `createStreamPause` is reused as it is.
- **Wake.** A tab that becomes visible while the stream is paused posts `wake`; the leader reopens, the tab resyncs by 5.3. A frozen leader is covered by the per-tab fallback.
- **`keepOpen` becomes cheap.** One editor tab holding the stream costs one connection. The editors may keep it.
- **Events in a hidden tab.** A hidden follower's handlers run (messages are not rAF-bound) and feed the frame batcher of ADR-190 5.8: per-key last-write-wins, flushed when the tab is shown or by the timer; past `maxPending` the tab marks itself stale and revalidates when shown.
- **The wipe is its own signal** on its own channel `oa-session` (ADR-194). The leader's `closed` only ends the stream and never carries data. A wipe leaves a tombstone so a late `ev` cannot refill the cache.
- **The server ends the stream of a revoked or expired session.** `event_stream` (`openartifact_core/events.py:243`) gets a `usable()` callback that `api/events.py` supplies. It calls `SessionService.usable(session_id)`:
  - it is **async and re-reads the session row on every call** (a row read once at stream open could never see a later revoke);
  - it is **read-only**: it applies the idle and expiry rule (`SessionService._usable`, `sessions.py:123`) and does **not** write `last_seen_at`. `verify` (`sessions.py:142`) writes it at most once a minute and would keep an idle tab's session alive forever, so the idle limit, the only bound against "continue where you left off", would never fire;
  - it is **true when the request has no session cookie** (a bearer header, or open mode: no row exists, `security.py:235`). **A cookie always reads its row**, a browser signed in with the token included (`kind == "token"` rows exist).

  The loop calls the check in **both** places: in the `TimeoutError` branch at each heartbeat, and **when an event is about to be yielded**, as a clock check: it runs the check when 15 s of monotonic time have passed since the last call, so a flood of events costs one read per 15 s. (The generator reaches the heartbeat branch only when the stream is idle for 15 s, so a busy board stream would otherwise never be checked.) So a revoked session ends the stream **within 15 s**, idle or busy. The tests inject the clock. When the check answers false the generator returns; the browser's reconnect answers `401`; the leader posts `closed`; every tab runs `onClosed` (the board shows "live updates stopped") and the cache wipe runs.
  **A check that raises is no answer** (the database may be locked for a moment, e.g. during a `VACUUM`): the stream stays open and the check is asked again at the next occasion (the next heartbeat, or before the next event once `CHECK_EVERY` has passed). `CHECK_FAILURES_BEFORE_END` (3, next to `CHECK_EVERY` in `openartifact_core/events.py`) failures in a row end the stream, so a database that is gone does not keep streams nobody can vouch for; one answer, true or false, resets the count. Each failure is logged once with its traceback and the end after the third says so. A check that answers false ends the stream at once, as before. Before this, one failed read ended every open stream at its next heartbeat; the reconnect then read the session again and, when that failed too, the browser gave up for good.
- **`GET /api/session` is served outside the access gate.** `AccessGate` runs `verify`, which writes `last_seen_at`, for every path outside `OPEN_PATHS` (`security.py:42`). Behind the gate the call would renew the session before its handler ran. The path is added to `OPEN_PATHS`; its handler (`api/session_check.py`, not the operator's session list `/api/sessions`) reads the cookie itself and answers from `usable`: `204` or `401`, `no-store`. *(The client sends these pings: `static/js/wipe.js` `checkSession`, asked once when the stream closes for good and when a tab becomes visible, ADR-194 5.4.)* The pings of an idle tab (one per stream reconnect) therefore never renew the session and the idle limit still fires.
- The cookie jar is per profile, so all tabs have the same session. Another origin (`localhost` against `127.0.0.1`) is another channel and another stream, which is correct.
- **Security.** The channel is same-origin and same-profile; any script that can listen already runs in a page that can call the API with the same cookie. Events carry what the stream always carried: no token, never an argument or a result of an agent tool call. Nothing new is exposed.

#### 5.5 Contract and compatibility

- `tasks/events.js` stays the public module: `connectEvents`, `EVENT_TYPES` (the string `test_event_contract.py` reads), the same options. Its body picks a transport (`selectTransport`) and delegates.
- The new modules live in `static/js/events/`. The Python contract test gains one name, `stream.open`, as a server-only event.
- `max_subscribers` stays 50. With one stream per browser, the 503 becomes a limit on browsers, not on tabs.
- One file is shared: `tasks/events.js` is edited by the leader and by the cache-tag map; the changes are sequenced, not parallel.

#### 5.6 Tests that guard it

Deterministic: injected clocks, `asyncio.Event` gates, `page.route` holds.

- `leader.js` unit tests with an injected clock (no wait for the 1.5 s and 45 s timers); e2e with a real second page for close and crash.
- `resync-model.js`: `none` below `MAX_SKIP_MS`, conditional GETs above it; `unknown` bumps the generation.
- The convergence test of 5.3.
- Two bindings on one channel ignore each other; a message without `b` is dropped.
- Server: a revoke after the stream opened is seen on an idle stream (a controlled heartbeat) and on a busy one (the injected clock passes 15 s); token and open mode are always usable; **`last_seen_at` is unchanged** after a heartbeat check and after `GET /api/session`, read before and after with a controlled clock past the one-minute write threshold; the idle tab then reaches the idle limit.
- `selectTransport` returns today's hub without `navigator.locks`; `test_event_contract.py` still passes with `stream.open`.

### 6. Consequences

**Easier**

- Five tabs hold one connection instead of five. The 20 to 70 s load of ADR-011 cannot come back by opening tabs. The server's subscriber count tracks browsers.
- A tab shown after a pause costs no request if nothing happened, and a revalidation (headers, `304`) if something did, instead of eight requests and a full re-render.
- The invalidation of the cache is done once per event in every tab, hidden or not.

**Harder**

- Two new failure modes: a leader that stalls (covered by `who`, the per-tab fallback and the e2e tests), and a message protocol between tabs of different page versions during a release. Messages carry `v`; a tab ignores a `v` it does not know and falls back to its own stream by `selectTransport` after 3 s without `state`. A message of another binding is ignored the same way.
- `navigator.locks` and `BroadcastChannel` need a modern browser. Without the first, today's per-tab behaviour remains and the benefit is absent there.
- A hidden follower's handlers run in a throttled tab; they must do little, which the frame batcher ensures.

**Not decided / not built**

- Replay by `Last-Event-ID` (interface-ready), per-subscriber filtering on the server, a server-side debounce of `task.updated` bursts per card.
- Dropping `keepOpen` of the editors: an independent change.
- Leader presence by locks, and lock steal.
- An endpoint for event or cache counters: counters go to logs and test hooks.
- Whether the hello frame is worth a server change. The alternative without any server change is "`gap = unknown` on every reconnect", which keeps today's cost on reconnect and gains only the single connection. The hello is decided; it is one added event type.

## Update (2026-12-20): how long a revoked session can keep listening

Section 5.4 says a revoked session ends the stream "within 15 s". That holds only for a quiet stream whose check answers. Counted from the last check before the revoke, with the constants of `openartifact_core/events.py` (`CHECK_EVERY` 15 s, the `heartbeat` argument of `event_stream` 15 s, `CHECK_FAILURES_BEFORE_END` 3) and the two places where the check is asked (each heartbeat; before an event is yielded when `CHECK_EVERY` of the clock has passed since the last asking):

| Case | Quiet stream (a check at every heartbeat) | Busy stream (a check before an event once `CHECK_EVERY` has passed) |
|------|------------------------------------------|---------------------------------------------------------------------|
| every check answers, the first answer is false | 15 s (1 heartbeat) | under 30 s |
| one check raises, the next answers false | 30 s (2 heartbeats) | under 60 s |
| every check raises (`CHECK_FAILURES_BEFORE_END` failures in a row) | 45 s (3 heartbeats) | under 90 s |

Each figure comes on top of the time the checks themselves take (a locked database can make a check slow). The busy bound is less than twice `CHECK_EVERY` per asking, not one `CHECK_EVERY`: with events a little less than a heartbeat apart no heartbeat fires, and the first event that comes after `CHECK_EVERY` has passed can be the second one after the last asking, so the gap approaches twice `CHECK_EVERY` and never reaches it. The quiet figures were also run with a check that raises and a heartbeat of 0.1 s: the stream ended after 3.08, 2.01 and 1.0 heartbeats for three raises, one raise then false, and false. The busy figures are derived from the code, not measured. The count of failures is reset by any answer, so a raise followed by a true answer starts again at zero. The docstring of `event_stream` and row T6 of [ADR-194](194-data-in-the-browser-never-outlives-the-login-session.md) state the same figures.
