# ADR-192: Caching layers and what may never be cached

**Status:** Accepted  
**Date:** 2026-12-19  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** —  
**Amended by:** —  
**Relates to:** [ADR-190](190-pages-load-by-priority-from-a-server-rendered-manifest.md) (the client cache sends `If-None-Match` itself), [ADR-191](191-graphs-and-the-board-are-read-from-snapshots-identified-by-content-hashes.md) (snapshots, the commit tap, the board's body-hash validator), [ADR-194](194-data-in-the-browser-never-outlives-the-login-session.md) (**owns the `Cache-Control` of every response**; this ADR does not override it), [ADR-188](188-static-files-are-served-before-the-middleware-stack-precompressed.md) (compression, the fast-static index), [ADR-094](094-one-process-per-data-directory-lock.md), [ADR-017](017-request-hardening-and-signed-sessions.md) (not changed), [ADR-189](189-performance-budgets-are-counted-not-timed.md) (counted budgets)  
**Implemented in:** not yet. Implementation follows in separate pull requests. Planned: `openartifact/cache/` (`ttl_cache.py`, `http_cache.py`, `tags.py`), `openartifact/catalogue/` (the node-type catalogue and its overlay), the handlers of the table in 5.8; no cache endpoint  
**Affected chapters:** the arc42 chapters 08 (cross-cutting concepts), 10 and 11 (the process-local bus and cache) are updated with the implementation  

### 1. Title

Which responses may be kept, validated or recomputed less often, by which mechanism, for how long, who evicts them, and which ones may never be kept at all?

### 2. Context

- **No response carries a validator or a freshness rule.** `Cache-Control` is set once in the package, on the event stream (`api/events.py:103`). There is no `ETag`, no `If-None-Match`, no `Last-Modified` on any API answer. A recorded load shows 0 from cache, 0 `304`, 240 requests sent. `/api/node-types` is 178 KB and changes only with a release or a saved layout.
- **No server-side cache.** The only memoization is `lru_cache` on settings and a few static tables. `app_settings` rows are parsed again per request (`/api/tasks` reads them five times).
- **One process per data directory** (ADR-094). The event bus, the run engine and the registry of Code processes live in that process. The lock is "availability over enforcement", and a counted lock lets several application objects share one process (tests keep two or three apps on one data directory). A cache must therefore belong to **an application object** (`app.state`), not to a module.
- **Sessions.** `AccessGate` reads `browser_sessions` for every request with a cookie; `last_seen_at` is written at most once a minute (`SEEN_EVERY`). A trivial authenticated endpoint costs 3.4 to 4.5 ms against 0.7 ms for `/health`. A 10 s cache would save about 1 ms a call and 34 to 41 ms of a cold board or editor load, and nothing on lists.
- **Secrets.** No page endpoint decrypts anything. Decryption happens only in `SecretStore.plain_values` for `GET .../check` without `scope=references`: 5 decrypts, 0.12 ms, of a 73 ms call. `/api/providers` reads only the secret *names*.
- **Expensive, repeated status reads:**
  - `GET /api/settings/storage` sums a correlated `length(CAST(output AS BLOB))` scan over all executions and opens a second SQLite connection for `dbstat`. 30 ms in isolation, 129 to 209 ms in the page, and the personal settings page asks **twice** in one wave: about 130 ms of the page.
  - `GET /api/settings/runtimes` with a reachable runner calls `tools()`, which runs **a sandbox job per call**. The live cost is unmeasured (3 ms in the copy, which has no runner); the mechanism is certain.
  - `GET /api/providers`: 1 + 2P queries, `SecretStore.names()` once per provider, 483 models built per call; 54 to 120 ms, the largest API on the editor pages.
- **Per-person data is rare.** The acting person decides authors, watches and notifications. Most configuration is instance-wide. What differs between callers is the **access class**: `require_operator` admits the environment token and a signed-in browser and refuses a managed token.

What the measurements say. Static files through the whole stack and no compression were the biggest lever and are ADR-188. A zero-cost `/api/tasks` or `/api/node-types` body gained 96 ms and 0 ms, so caching a response on the server is not by itself a latency lever on localhost. The case for this ADR is (a) bytes on the tunnel (`304`, no body), (b) load on the one event loop that all tabs share (six tabs: 1,430 ms for the board wave against 172 ms for one), (c) two expensive status calls, and (d) correct invalidation as a precondition for ADR-191.

### 3. Decision Drivers

- Safety first: nothing is served to a caller that may not see it, nothing secret is kept longer than needed, and a stale answer after a revocation or a save is a bug, not a trade-off.
- **A validator is correct by construction or it is not used.** A validator computed from an input list is a promise that the list is complete forever.
- One mechanism per job, each a small module with its own tests.
- Staleness bounded by something other than good behaviour: a TTL, a database hook, a counter.
- Deterministic tests: an injectable clock and counters, not timing.
- Do not build what the measurements do not justify (secrets, a session cache).

### 4. Considered Options

- **HTTP validators only, no server cache.** Correct and simple. Does nothing for `storage`, `runtimes`, or six tabs asking at once. Kept as the base; not enough alone.
- **A library (`cachetools`, `aiocache`).** Neither offers tags, a generation guard against the load-during-invalidate race, or single-flight with a shielded loader without glue. A new dependency in the locked build for 150 lines. Rejected.
- **Invalidate from `EventBus` events.** Rejected as the primary source. The bus is a fire-and-forget fan-out to browsers; not every write publishes (a pure node move publishes nothing); some events are published after the response.
- **Invalidate from the database session's commit (chosen, later).** It sees every write of every path, before `commit()` returns. Shared with ADR-191.
- **A shared cache (Redis, memcached).** Contradicts ADR-020 and ADR-094.
- **A cards revision as the board's validator.** Rejected in ADR-191 (section 4, option E): the board response has inputs no table counter covers. The board's validator is a hash of the response body (5.2).

### 5. Decision

#### 5.1 `TtlCache`: the minimum first

The first adopters (the storage and runtimes status) need only single-flight, a TTL and an explicit `invalidate`. Tags, `negative_ttl`, a parsed settings view and tap-driven eviction come **only when an adopter needs them**, each in the same change as that adopter.

Module `openartifact/cache/ttl_cache.py`. One instance per application object (`app.state.cache`); never a module global.

```python
Scope = Global | Person(id: str) | Session(id: str)            # required, no default
Key   = tuple[str, Scope, *tuple[Hashable, ...]]               # (namespace, scope, parts...)

class TtlCache:
    def __init__(self, *, clock=time.monotonic, max_entries=512, max_bytes=16 << 20) -> None: ...
    async def get_or_load(self, key: Key, loader: Callable[[], Awaitable[Rendered]], *, ttl: float,
                          tags: Collection[str] = (),                    # later
                          negative_ttl: float | None = None) -> Rendered: ...   # later
    def invalidate_key(self, key: Key) -> bool          # explicit invalidation (bumps the key's generation)
    def clear(self, namespace: str) -> int
    def peek(self, key: Key) -> Rendered | None         # tests
    def put(self, key: Key, value: Rendered, *, ttl: float) -> None   # later: write-through by the tap
    def invalidate(self, *tags: str) -> int             # later: with the tap
    def stats(self) -> Mapping[str, NamespaceStats]     # logs and the test hook only
```

- **Values are immutable and already serialized:** `Rendered(body: bytes, media_type: str, etag: str | None)`. The cache never holds a live object, so no caller can mutate what another receives, a hit skips response-model validation, and a leak across users by aliasing is impossible.
- **Single-flight.** Concurrent `get_or_load` of one key share one loader run. The loader runs in a task owned by the cache and awaited through `asyncio.shield`, so cancelling the first request does not cancel the others. A loader that raises is **not cached**.
- **Generation guard.** `invalidate_key` drops the entry and bumps the key's generation. A loader records the generation at its start and its result is stored only if it did not change (`stale_rejected` counts the ones that did not). This closes the race "a load that began before the write finishes after the invalidation and stores the old value".
- **Bounds.** TTL on a monotonic clock that tests replace by a counter; LRU by entries and by bytes. A TTL is always given, even where invalidation is exact: it bounds a missed path.
- **Counters** per namespace (`hits`, `misses`, `loads`, `coalesced`, `invalidations`, `stale_rejected`, `evicted`, `bytes`) go to the logs and a test hook. There is no endpoint. No secret, key part or value is in a counter.

#### 5.2 Validators: `ETag` and `304`

**The header policy is not decided here.** ADR-194 5.2 fixes it: every response that is not public static sends `Cache-Control: no-store` (HTML, all `/api/*` JSON including errors and `304`s, the event stream). Only real files under `/static/<build>/` are `public, max-age=31536000, immutable`; every other answer under `/static`, a 404 and a path-traversal attempt included, is `no-store`. Nothing in `/api/` is ever `public`, `private` with a `max-age`, or `no-cache`: `no-cache` still lets the browser write the body to disk.

What stays is the **validator**. The server sends an `ETag` and answers `304` to `If-None-Match`. The client's own cache keeps the body in memory and `sessionStorage` and sends `If-None-Match` as a request header set by script, which the browser passes through.

```python
def etag_of(*parts: str | bytes) -> str                      # W/"<32 hex of sha256 over the parts>"
def not_modified(request: Request, etag: str) -> Response | None
def respond(request: Request, rendered: Rendered, *, validated: bool) -> Response
#   validated=True : ETag + conditional answer;  validated=False : no ETag at all (the "never" class of 5.4)
```

- **Weak validators** (`W/"..."`): conditional `GET` uses weak comparison, and a weak tag survives the compression layer of ADR-188, which changes the bytes and not the state.
- The check happens **inside the handler**, after the dependencies (`AccessGate`, `require_operator`) ran. A `304` is never produced before the gate. `If-None-Match` takes a list, `W/` and `*`; it is honoured for `GET` and `HEAD` only and never for a non-`2xx` state.
- **Paged lists:** the `ETag` covers the page and the total (`etag_of(<query>, total, <page ids and versions>)`), so a `304` can never hide a changed total. `X-Total-Count` is sent on every `200`; the client stores it with the entry.
- **Two kinds of validator:**
  - *Body hash.* A hash of the response bytes: always correct, saves the bytes, not the work. **The default, and the only validator of the board's data responses** (`/api/tasks` and its lane-filtered variants, `/api/archive`). It cannot be wrong, whatever the inputs are. The page manifest never renders it.
  - *Input hash.* `etag_of(release, language, <version of every input>)`, computed **before** the body is built, so a match answers without building anything. Allowed only where the inputs are a **closed, enumerable list that one module owns**: `node-types`, `forms` and the overlay (release, language, the `ui_layout` document, the code-node switches of `Settings`). Never for the board.
- **`no-store` placement (ADR-194):** `HeaderPolicy.headers()` adds `Cache-Control: no-store` to the list it returns, so the 500 handler (`http_stack.py`), which has no existing header, gets it. `SecurityHeaders.with_headers` **replaces** an existing `Cache-Control` of a non-public response (today it appends only when absent). `not_modified` sets no `Cache-Control` and relies on both. The header matrix test covers `304` and `500`.

**Node types: a static catalogue plus a small overlay.** `/api/node-types` (178 to 182 KB) mixes three things with different lifetimes: the shipped kinds (per release and language), the saved arrangement (`apply_layout`, `ui/layout.py`, which holds custom area titles that are user data) and the instance's `unavailable` flags (from `Settings`). It is split:

- **Catalogue** (public, per release, per language): the descriptors of every registered kind, localized, **without** arrangement and **without** the `unavailable` flags. It is built once at start (so extension kinds are in it) and served at **`/static/<build>/catalogue/<lang>.json`**, generated into the ADR-188 fast-static index, `public, max-age=31536000, immutable`, gzip precompressed. It is the **one public immutable path class** (`/static/<build>/...`) that ADR-194 knows; no second class exists. It holds no user-defined name. **The `<build>` fingerprint covers the generated bytes.** `fingerprint()` hashes only the static directories, but the catalogue comes from the node manifests and the registry, and the dictionary from `i18n/locales/*.json`. Both are generated before the fingerprint is taken and hashed into it, so a release that changes only a translation or a manifest gets a new `<build>` and never serves a stale one-year file. Test: change one locale string, then one node manifest field; each changes `<build>`.
- **Overlay** (`GET /api/node-types/overlay`, `no-store`, weak input-hash `ETag` over release, `ui_layout` and the code-node switches): the saved arrangement entries and the `unavailable` map, a few KB.
- The editor merges the two with the rules of `apply_layout`. A parity test asserts `merge(catalogue, overlay)` equals today's `/api/node-types` body for a fixture with a saved arrangement and a disabled code switch. `GET /api/node-types` stays, unchanged, for the integration API and old clients, until the last reader is gone.
- The catalogue URL carries the language; the overlay is language-neutral.

Effect: the warm path falls from 182 KB to 0 (the immutable URL) plus a few KB of overlay (`304` or none). Cold, the catalogue is P2, off the critical path; the editor's first draw reads the `kinds` of the snapshot (ADR-191).

**Compression** is ADR-188's (`CompressResponses`, `GET` and `HEAD` only). This ADR adds no compression layer; it only states that weak validators survive it.

**Per kind of response** (the second column is ADR-194's; the third is this ADR's):

| Kind | `Cache-Control` | Validator |
|---|---|---|
| fingerprinted static file, dictionary container, catalogue | `public, max-age=31536000, immutable` | none: the URL is the version |
| HTML page | `no-store` | none (rebuilt; compressed by ADR-188) |
| data: lists, settings, snapshots, manifest, status, the board | `no-store` | weak `ETag`; `Vary: Accept-Language` where the body is localized |
| anything with a secret, credential, token, session, security event, assistant message, execution output | `no-store` | **no `ETag`** (5.4) |
| write responses, errors, the event stream | `no-store` | none |

#### 5.3 Invalidation: explicit domain calls first, the commit tap later, TTL

The first adopters invalidate by **explicit domain calls** and the TTL. The commit tap (ADR-191 5.5.1) is the riskiest piece of the plan: it gets an independent high-level review, is built empty first, and each adopter of tags is added behind it one area at a time. Until then no tag below is live.

1. **Commit tap (later).** One declarative table maps *table (and, where it matters, columns) to tags*; the listener flags tags while the session flushes (`after_flush` for instances, `do_orm_execute` for bulk statements) and evicts after the commit, before `commit()` returns. A rollback clears the flags. A column filter keeps `last_seen_at`, `execution_seq` and `updated_at` from evicting anything.

   ```python
   TAGS = {
     "llm_providers": Watch(tags={"providers", "assistant-options"}),
     "llm_models":    Watch(tags={"providers", "assistant-options"}),
     "secrets":       Watch(columns={"name"}, tags={"providers", "secret-names"}),   # names only; never values
     "agents":        Watch(tags={"agents"}),  "agent_versions": Watch(tags={"agents"}),
     "app_settings":  Watch(key_tags=lambda key: {f"setting:{key}"}),               # per key; a bulk statement flags all "setting:*"
     "graphs": ..., "graph_nodes": ..., "graph_edges": ..., "graph_versions": ...   # ADR-191
   }
   ```

   There is **no board entry**: the board has no server cache and no revision (ADR-191), so no table list has to stay complete for it.
2. **Explicit domain calls (first adopters).** `clean_storage` calls `invalidate_key` of the storage status. For state that is not in the database, the runtimes manager invalidates before and after an install or rollback, because the tools volume changes outside any session.
3. **TTL (the bound).** Every entry has one. It is the maximum staleness of a path nobody found (a test session maker, a second process when the lock could not be taken).
4. **Counters make a missed path visible.** A test writes through every public mutator and asserts the cached answer equals a fresh one with the TTL set to infinity and the clock frozen: that proves invalidation, not expiry, did the work.

#### 5.4 What may never be cached

Never in the `TtlCache`, never with an `ETag` (so the client cache has nothing to revalidate and, by the allowlist of ADR-190 5.6, never stores them):

- **Secrets and credentials:** `SecretStore.plain_values` and `resolve`, the check route's decrypted values, secret and credential bodies, internal and external tokens, API tokens, OIDC state and codes, the `Authorization` header and cookies. `/api/secrets*`, `/api/credentials*`.
- **Sessions and security:** `/api/sessions`, `/api/security-events`, login and logout, the sign-in pages.
- **Identity-bound data not cached at all:** per-person notifications and watches, the activity of a card.
- **Output of executions and tools:** steps, workbench files, execution context, `last-result`, agent turns, mock results.
- **Live state that changes without a commit we see:** the event stream, the queue, `busy` flags of the runtimes manager, the stop switch (`/api/settings/stop`: a safety control, always read fresh; the server renders it into the no-store HTML on every request, it is never stored in the client data cache or a server cache, and after load the client learns of changes from the event stream).
- **Every write response**, and every `GET` that starts something (dry run, install, clean).
- **Failures:** an error is never stored; a `304` is never produced for a non-`2xx` state.
- **Before the gate:** nothing is answered from a cache before `AccessGate` and the route's dependencies ran.

#### 5.5 The cross-user isolation rule

1. A cache key has the form `(namespace, scope, ...)` and **`scope` is required, with no default.** `Global` is chosen on purpose and comes with a reason string that tests list. `Person(id)` is taken from `identity.current_or_operator()`; `Session(id)` from `security.current_session`.
2. **The access class is part of the key wherever a route is gated by it.** A response of a route with `Depends(require_operator)` is cached under `("..", Global, "operator")`, and the handler (and so the gate) runs before the cache is consulted. Where one route returns different bodies to different access classes, the class goes into the key.
3. No object, no mutable value and no `Request` in a cache entry: only bytes.
4. **Language** is part of the key and of `Vary` for every localized body.
5. `tests/test_cache_isolation.py` enumerates every call site of `get_or_load` and `put`, fails when `scope` is missing or when a handler that reads `identity` or `access` uses `Global`, and runs every cached endpoint as two persons and as operator and managed token with different data, asserting that no body crosses.
6. ETags are validators of a state, not of a user, and are compared only by the same browser.

#### 5.6 No session verification cache

None is built or planned. It would save about 1 ms per request and 34 to 41 ms of a cold load, add up to 10 s of staleness to policy changes, and need a security review of `sessions.py` and `security.py`. `SessionService.verify` stays as it is. It is reconsidered only if a measurement after the other work still shows the lookup on the critical path; that would be a new ADR.

#### 5.7 Secrets: no cache is built

Decryption is 0.12 ms for 5 decrypts, 1.0 ms of a 73 ms call. **No secret is cached.** If a future endpoint needs one: memory only, a `Secret` wrapper whose `repr` and `str` are redacted and which `stats()`, logs and exception messages exclude; key `(name, version)`, TTL 60 s at most, scope `Global` for the operator's own use only; evicted by any write to `secrets`; never in an `ETag`, never in `Rendered`, never across processes. A test (the secret, percent-encoded, Base64 and JSON-escaped, appears in no response, event, log line or `stats()`) is a precondition for building it.

#### 5.8 Status caches: storage and runtimes

These are the first adopters of `TtlCache` and need nothing beyond single-flight, TTL and explicit invalidation.

| Status | Cache | Invalidated by | Notes |
|---|---|---|---|
| `GET /api/settings/storage` | `TtlCache` 30 s, `Global`, single flight | `invalidate_key` in `clean_storage` and when a `storage_*` setting is saved; the TTL covers growth by runs | the figure includes `graph_snapshots` (content data, ADR-191). `engine/storage.py` is not edited for this |
| `GET /api/settings/runtimes` | the expensive part only: `ToolsStatus` from `tools()` in `TtlCache` 30 s, single flight, operator class in the key; a failed read is not cached | `invalidate_key` before and after install and rollback; `?refresh=1` (operator) forces a load only if a measurement proves it needed | `busy`, `installing` and `can_install` are composed per call from the manager's live state. The Runtimes tab reads it when first shown (ADR-011 update) |

**Personal settings ask for the storage status once, and only when the Storage tab (or a component that shows it) needs it.** The General form no longer waits for it. Measured gain: 130 ms of the page. Concurrent callers share one load. The status is read when the Storage tab is shown whether or not the layout shows the database section (`storage-database`, hidable): the page reads it once (`readStorage` in `settings/personal-page.js`), the forms take the defaults and the most of the limits from it, and the panel, when there is one, draws it from the same read. A status that cannot be read is said in the page's banner with its retry, also without the panel.

#### 5.9 The per-endpoint table

`ETag`: **B** body hash; **I** input hash; **S** snapshot hash (ADR-191); **-** none.

| Endpoint | `ETag` | Server cache | Invalidated by | Notes |
|---|---|---|---|---|
| `/static/<build>/catalogue/<lang>.json` | none (immutable URL) | generated at start into the fast-static index | a new release | 178 KB, public, compressed; no arrangement, no `unavailable` |
| `GET /api/node-types/overlay` | **I** | none: a `304` builds nothing | `ui_layout` setting (the input hash reads it) | a few KB |
| `GET /api/node-types`, `/api/forms*` | **I** | none | as the overlay | kept for the integration API; no localhost gain, the gain is bytes on the tunnel |
| settings JSON, instance-wide (`run-limits`, `retention`, `assistant`, handbook) | **B** | none first; a parsed settings view only when the tap exists and a measurement wants it | write of that key; `settings.changed` for browsers | not per person; never `/api/settings/stop` |
| personal settings (`personal`, kept per acting person under `personal.<person>.<name>`, `personal_settings.py`) | **B** | none; any future server cache needs `Person` scope (5.5), never `Global` | write of that key; `settings.changed` for browsers | per person; never `/api/settings/stop` |
| `GET /api/settings/storage`, `/runtimes` | **B** | see 5.8 | see 5.8 | |
| `GET /api/providers*` | **B** | optional, after the N+1 is fixed (`names()` once per request): `TtlCache` 60 s, tags `providers`, `secret-names`, operator class | `llm_providers`, `llm_models`, `secrets.name`; `providers.changed` | names and `secret_exists` only; no secret value is ever in this response or cache |
| `GET /api/agents*` | **B** | none first (15 ms, 5 SQL) | `agents`, `agent_versions` | `runtime-catalog` is static per release: **I** |
| `GET /api/settings/assistant/options` | **B** | `TtlCache` 60 s, tags `providers`, `secret-names`, `assistant-options` | as providers | 72.6 KB, 11 SQL, builds 483 models |
| `GET /api/pipelines/{id}/snapshot`, `/api/actions/{id}/snapshot` | **S** | none: the stored row is the cache | triggers and the commit hook (ADR-191) | language-neutral |
| `GET /api/{pipelines,actions}/{id}/contracts` (bridge) | **B** | none | | replaces 8 single contract calls until snapshots land |
| paged lists (pipelines, actions, agents, guards, credentials, providers) | **B** over page and total | none; they read `draft_changed` and `node_count` from the snapshot rows once those exist | | `limit`, `offset`, `X-Total-Count`; tags and search applied **before** paging |
| `GET /api/board/manifest` and the lanes block of `/` | **B** (the manifest hash) | none first (derived on every call, 1.2 ms) | | a later `TtlCache` of 5 s only if measured |
| `GET /api/tasks?lanes=expanded`, `?lane=<id>`, `/api/archive` | **B**, never **I** | none (query variants are unbounded) | | `304` saves bytes, not server work; the manifest never renders it (ADR-191 5.5) |
| `GET /api/runs`, executions, flow, steps | **B** at most; steps and outputs none | none | | live data and node output |
| `/api/secrets*`, `/api/credentials*`, `/api/sessions`, `/api/security-events`, tokens, `.../check`, `last-result`, assistant chat, `/api/events`, `/api/settings/stop`, every write | **none** | **never** | | 5.4 |

#### 5.10 Tests that guard it

Deterministic.

- **`TtlCache`** with an injected clock: a hit within the TTL, a miss after; 50 tasks asking for one key run the loader once (`loads == 1`, `coalesced == 49`); a loader that raises is not stored and every waiter sees the exception; cancelling the first caller does not cancel the load; `invalidate_key` drops exactly that entry; **the generation guard:** a load held on an `asyncio.Event` while the key is invalidated and then released is returned to its caller but not stored (`stale_rejected == 1`); LRU by entries and bytes; `scope` omitted is a `TypeError`.
- **Counters and budgets ([ADR-189](189-performance-budgets-are-counted-not-timed.md)):** for each endpoint with a server cache, the second call executes 0 statements and `hits` rose by one; after a write through a real route the next call executes statements again and equals a fresh read.
- **Invalidation by every path:** for each tag, a parametrized test writes through the public mutators, a raw bulk `update(...)`, a rollback and a savepoint, with `ttl = inf` and a frozen clock: committed writes evict, a rolled-back one does not.
- **Validators:** matching, non-matching, list, `W/`, `*`; a `304` carries `ETag`, `Cache-Control: no-store` and `Vary`; a `POST` ignores `If-None-Match`; no `304` for an unauthenticated request or for a managed token on an operator route; input-hash kinds perform 0 statements on a `304`; the routes of 5.4 are listed and tested to have no `ETag`; a paged list's `ETag` changes when only the total changes.
- **Board validator:** see ADR-191 5.9: an unchanged board gives `304`; each listed change gives a `200` with the new body.
- **Isolation (5.5):** the enumeration test; two persons and operator versus managed token.
- **Node types:** `merge(catalogue, overlay)` equals the body of `GET /api/node-types`; the catalogue holds no `unavailable` and no arrangement title; its URL changes with the build (one locale string or one manifest field changes it) and with the language; the overlay `304`s with 0 statements.
- **Header matrix:** `no-store` on `200`, `304`, `4xx` and the 500 handler, exactly one `Cache-Control` value on each.
- **Never cached:** the routes of 5.4 are listed by path and method and asserted `no-store` and without `ETag`; a source scan asserts no `get_or_load` call in `credentials/`, `sessions.py` or `security.py`.
- **Secrets:** a canary secret is stored, every cached endpoint is called, and the canary is in no body, no `stats()`, no log.
- **Status caches:** the storage scan runs once for two concurrent callers; the Personal page makes no storage request at load; `clean_storage` and a runtimes install each make the next call a miss.

### 6. Consequences

Budget effect (counted):

| Unit | Now | With this ADR |
|---|---|---|
| Bytes of `/api/node-types` on a warm load | 178 KB | 0 for the catalogue plus a few KB of overlay; off the critical path |
| `/api/settings/storage` scans per Personal page open | 2 (about 130 ms) | 0 at open, 1 on the Storage tab, shared by concurrent callers |
| `/api/settings/runtimes` sandbox jobs per call | 1 | at most 1 per 30 s, 0 until the tab is shown |
| SQL of the second cached `GET /api/settings/*` | 2 to 6 | 0 |
| Session lookups per page (13 board calls) | 13 | 13 (no session cache) |
| Bytes of an HTML page or JSON list on the wire | uncompressed | gzip (ADR-188) |

**Easier:** one place for every "may this be kept" decision; invalidation that does not depend on a route remembering; counters that turn "is it cached" into a test; a board validator that no one can break by adding a table.

**Harder:** a cache is a second source of truth. The safety net is the generation guard and the TTL (and, later, the commit tap), and each is tested. With `no-store`, the browser never reuses a body by itself: every warm reuse is the client cache's, validated by `ETag`. The board's `304` still runs the query.

**Not decided / not built:** a secret cache; a session verification cache; server caching of `/api/tasks` bodies; HTTP `stale-while-revalidate` (the client cache's job); a cache shared by several processes (ADR-094 forbids it; with the lock unavailable a second process sees at most a TTL of staleness, as the bus has the same limit).

**Stated limits.** These caches buy bytes and event-loop time, not localhost latency. The cost of `runtimes` on a live instance with a runner is not measured; the table assumes it is a container job, as the code says. The hook covers sessions made by `new_session`; the test suite's own session makers bypass it and rely on the TTL.
