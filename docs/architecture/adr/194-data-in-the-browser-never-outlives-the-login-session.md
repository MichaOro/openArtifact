# ADR-194: Data in the browser never outlives the login session

**Status:** Accepted  
**Date:** 2026-12-19  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** —  
**Amended by:** —  
**Relates to:** [ADR-190](190-pages-load-by-priority-from-a-server-rendered-manifest.md) (the resource cache lives inside these rules), [ADR-192](192-caching-layers-and-what-may-never-be-cached.md) (validators; this ADR owns the `Cache-Control` of every response), [ADR-193](193-one-event-stream-per-browser-shared-by-its-tabs.md) (the event channel and the end of a stream), [ADR-188](188-static-files-are-served-before-the-middleware-stack-precompressed.md) (the one public path class), [ADR-017](017-request-hardening-and-signed-sessions.md) (sessions, hardening)  
**Implemented in:** in part. Built: the header policy, `GET /api/session` and the stream check (server half); the storage registry (the registry lives in `static/js/theme.js`, a classic script that must run before any module; `static/js/storage.js` is the modules' door to it), `static/js/wipe.js`, the wipe on the login page, the logout form, a 401 and a lost session, and the `pageshow` guard (client half; it reveals a restored page after any `204` and does not yet tell one person from another, which needs the page binding). Still to follow in separate pull requests. Planned: `api/hardening.py` (`HeaderPolicy`, `SecurityHeaders`), `web/routes.py` (logout, `_session_response`), `oidc.py`, `sessions.py` (`usable`), `api/session_check.py`, `openartifact_core/events.py`, `static/js/storage.js`, `static/js/wipe.js`, `static/js/session-bus.js`, the client resource cache  
**Affected chapters:** guide [configuration](../../guides/configuration.md) (the session cookie option, the SSO logout URL, the limits of 5.6); the arc42 chapters 08 (a section "data in the browser") and 11 are updated with the implementation  

### 1. Title

How long may data of a user stay in the browser, where may it be kept, and what removes it?

### 2. Context

The owner's decision, binding: a browser on a shared machine is closed, and another person opens it. A fresh window must hold no openArtifact data in any storage or cache. Loading starts only after the page is opened **and** the user is authenticated (API-token login, or SSO through OIDC, Authelia on the owner's instance). The performance work adds a client data cache, so this has to be settled before it is built.

What two audits found (names, sizes and flags only; no values were read):

- **The HTTP disk cache holds user data.** HTML pages are `no-cache`, `/api/*` JSON has no `Cache-Control`, the event stream is `no-cache`. Nothing sends `no-store`. In Chromium the HTML (283 to 387 KB, with embedded data) and the API bodies (up to 76 KB) were written to disk, survived a browser close and a logout, and were read back offline after reopening.
- **The session cookie is persistent.** `oa_session` is HttpOnly, SameSite=strict, Secure on https, Max-Age 30 days, idle limit 7 days. A reopened profile is still logged in.
- **Logout is a plain form POST.** It revokes the row and deletes the cookie. It sends no `Clear-Site-Data` and clears no storage.
- **`localStorage` holds nine key families and is never cleared.** One holds content (`oa-node-clipboard`). Others name user objects (`oa-last-pipeline`, `oa-board-groups`, `oa-dry-run-card-<id>`). The rest are pure preferences: theme, sidebar, card navigation, answer rail, management view options, the `oa_lang` cookie. `sessionStorage` holds five assistant and navigation keys. IndexedDB, the Cache API, a service worker, `BroadcastChannel` and `pageshow` are not used.
- **Expiry is noticed late.** A 401 redirects only on the next API call through `http.js`. The `onClosed` handlers of the event stream are empty, so an idle tab keeps its data on screen. Other tabs are not told of a logout. **Revocation does not close open event streams:** after `POST /logout` the stream was still open 40 s later.
- **Before login the browser stores nothing but static assets.** This is correct and must stay so.
- **Back after logout** showed only the login redirect in Chromium: by chance (no bfcache hit), not by design.
- **Not known:** Firefox and Safari behaviour, https with a Secure cookie, the Authelia flow, the content of the stored values.

### 3. Decision Drivers

- The owner's rules are binding. Privacy outranks convenience, but the warm load target must stay reachable.
- A reload keeps the cache; a browser close drops it; all tabs of one browser share it; nothing exists before authentication; logout, a 401 and a change of identity wipe it.
- A single-user hobby app: the simplest mechanism that meets the rules, with the limits stated honestly instead of machinery that does not change the outcome.
- The owner reaches the app on `http://localhost:2909` over an SSH tunnel. That is a secure context, so Web Crypto works. A plain-http LAN address is not, and must still be safe: fall back, never weaker.
- Each rule needs a deterministic test that fails when the rule is broken.

### 4. Considered Options

#### 4.1 Where the client data cache lives

Requirements: R1 a reload keeps data; R2 a browser close drops it; R3 shared across tabs; R4 nothing exists before auth; R5 wiped on logout, 401 and identity change; R6 fast.

- **A. Memory only, plus `BroadcastChannel` to borrow from other tabs.** Meets everything except R1: a reload empties memory, and if it is the only tab there is nobody to borrow from. A reload is the most common action and exactly when the cache must help. Kept as the first layer, rejected as the only store.
- **B. `sessionStorage` per tab, plus `BroadcastChannel`.** R1 holds. R3 holds through the channel: a new tab starts empty, asks the others, and the first answers from memory. R4 holds because nothing writes before the first authenticated page. R5 is the app's wipe on a signal. R6 holds: reads are synchronous. R2 holds for a normal close, but "continue where you left off", session restore and crash recovery bring `sessionStorage` back, unencrypted, until it is wiped. Limits: about 5 MB, strings only, per tab.
- **C. IndexedDB or the Cache API, encrypted at rest with a per-session key.** Shared by all tabs, no quota problem. The key is the question. In memory only: a reload loses it (R1 fails). In `sessionStorage`: it dies exactly when the data would have died in option B and returns with it, so encryption adds nothing against the realistic threat and costs async reads. Derived by the server from the session and delivered in every authenticated `no-store` page: real crypto-shredding, but it needs `crypto.subtle`, an async decrypt before first paint and key rotation per login, and it protects only "profile files read, session gone", not a reopened browser with a valid cookie. Not chosen: complexity and an async path on the critical render, for a benefit that appears only if the cookie is already gone. It stays a documented upgrade.
- **D. Memory first, `sessionStorage` write-through second, `BroadcastChannel` for borrowing and wipe, a server-rendered binding to detect identity change, a TTL and a quota guard (chosen).** Option B with a memory layer in front.

#### 4.2 Header policy

A fixed policy per response kind (5.2). "No-cache plus ETag for user data" and "private, max-age=0" are rejected: both let the browser write the body to disk.

#### 4.3 What logout clears

Pure preferences stay in `localStorage` and survive. Everything else is wiped by the JS storage registry, the guaranteed layer. Logout sends `Clear-Site-Data: "cache"` only. `"storage"` would delete the preferences; `"cookies"` would delete `oa_lang`. A preference cookie (`oa_prefs`) that would have allowed `"storage"` is rejected: it adds a header to all 240 requests and a server read path for no gain over the registry.

### 5. Decision

#### 5.1 Threat model

Protected against:

| Scenario | Rule |
|---|---|
| Shared machine, browser closed, another person opens a new window | After close, no user data in the HTTP cache, storage or memory. The login is gone too: the session cookie ends with the browser (5.5) |
| Session restore ("continue where you left off", crash recovery) | Restored `sessionStorage` is bound to a page binding; a binding that does not match the server's is wiped before any module reads it. A restored session cookie is the honest limit (5.5, 5.6) |
| Logout | The server revokes; the response purges the HTTP cache; every tab is told on `oa-session`; the identity provider's session ends too (5.5) |
| Session expiry or revocation (idle tab) | Detected without a user action: the server closes the event stream (ADR-193 5.4); the visible-again ping and `onClosed` run the same 401 path. *Status: built (`connectEvents` of `static/js/tasks/events.js` and `checkSession` of `static/js/wipe.js`)* |
| Another identity in the same browser (relogin, another SSO user, token rotation) | The binding changes on every login and includes the person id; a changed binding wipes the namespace before the first read; channel messages of another binding are ignored |
| Several tabs | One wipe signal reaches all; borrowing is memory to memory between tabs of the same binding |
| Several browsers or profiles | Each has its own session and cache and shares nothing. A server-side revocation reaches them through the 401 path |
| Intermediaries (tunnel, proxy) | `no-store` on every non-public response, the 500 answer included |

Not protected (5.6): anyone who already holds a valid session cookie, anyone who reads the profile directory of a running or crashed browser, malware, extensions, XSS, and browser features outside the app (password manager, history and tab titles, thumbnails, swap, downloads, the OS clipboard).

#### 5.2 Header policy per response kind

One rule in two parts, because the code that adds a header and the code that replaces one are different functions today. The rule is by path class, so a new route is safe by default:

1. `HeaderPolicy.headers()` (`api/hardening.py:194`) returns the header list and gains `Cache-Control: no-store` for every non-public path. The 500 handler (`http_stack.py:93`) runs outside every middleware, has no header to replace, and builds its headers from `HeaderPolicy`, so it gets `no-store` through this part alone. With `debug` on its body is `Error: <exception text>`, which can contain data.
2. `SecurityHeaders.with_headers` (`hardening.py:220`) today appends a `Cache-Control` only when the response has none. It is changed to **replace** an existing `Cache-Control` of a non-public response (the event stream sets its own at `api/events.py:103`; the HTML default is `no-cache`). This makes "exactly one value" true. The rule acts only when the response carries its own `Cache-Control`, so a slow-path `/static/` response keeps `public, max-age=31536000, immutable`.

| Response | `Cache-Control` | Notes |
|---|---|---|
| everything not listed below: HTML pages, `/login` and its error re-render, `/api/*` JSON including errors and 401, 403, 404, 422, 5xx, the 500 answer, snapshots, manifests, downloads, redirects, `304`s | `no-store` | default for every path that is not public static |
| `/api/events` (event stream) | `no-store, no-transform` (was `no-cache`) | `no-transform` keeps a proxy from compressing or buffering the stream; any route that sends `no-transform` (the MCP SDK's SSE answers on `/mcp` do) keeps it beside `no-store` |
| `/static/<build>/...` (fingerprinted, current build): **the one public immutable class** | `public, max-age=31536000, immutable` | served by the ADR-188 fast path, precompressed: code, styles, icons, the dictionary (`/static/<build>/i18n/<lang>.js`, a classic script named in the head, and `/static/<build>/i18n/<lang>/<container>.json`) and the node-type catalogue (`/static/<build>/catalogue/<lang>.json`), both generated at start into the fast-static index, and other content that is identical for every user and holds no user-defined name |
| every other answer under `/static`: an unfingerprinted path, another build, a `404`, a path-traversal attempt | `no-store` | only a real file under `/static/<build>/` is public; nothing else under `/static` is cached |
| `POST /logout` | `no-store` plus `Clear-Site-Data: "cache"` | the logout route marks its own answer and `SecurityHeaders.with_headers` turns the mark into the header, so a request a guard refuses before the route gets none; `HeaderPolicy.headers(path, scheme)` has none and the 500 handler uses it |

**Tests that change with this decision.** The rule changes `Cache-Control` of every non-static response to `no-store`. The behaviour changes on purpose (this section is the evidence), so these tests change with it, and the pull request lists each:

- `tests/fixtures/host_stack_golden.json` (through `tests/test_host_stack_golden.py`): every answer gains `cache-control: no-store`;
- `tests/test_web.py:407` (HTML was `no-cache`) and `:409` (an API answer had no `cache-control`);
- `tests/test_integration.py:491` (the event stream was `no-cache`);
- `tests/test_exception_handlers.py` (the 500 headers).

Rules that follow: nothing personal is served from `/static`. There is exactly one public immutable class, `/static/<build>/...`. The overlay of the node types (saved arrangement, unavailable flags) is a `no-store` API resource. Per-file content URLs that survive a release, if they are built, are for all assets at once (ADR-190). A guard test lists the static routes and fails if one is not public. `Pragma` and `Expires` are not needed.

**ETag and `304` still work.** The server keeps sending a weak `ETag` and answering `304` to `If-None-Match`. The client cache sends `If-None-Match` itself, as a request header set by script, and keeps the body. The browser passes script-set conditional headers through, so the script sees the `304` and reuses its copy (a probe showed a visible `304` under `no-store` and the default cache mode). The client fetches data with `cache: 'no-store'` as a second belt. The `304` carries `no-store` too. Early fetches are scripts in the head with the same options, never `<link rel=preload>` (a preload cannot set `cache:'no-store'` or `If-None-Match`).

**Cost: bfcache.** `no-store` on the main resource keeps most browsers from restoring the page from the back/forward cache. We accept the loss: a warm reload costs one conditional request, which is the speed the owner targets. Where a page is restored anyway, a guard applies:

- the `pageshow` handler lives in the blocking head script, not in a module;
- on `event.persisted` it hides the document **synchronously** (`document.documentElement.hidden = true`) and calls `GET /api/session`: `204` reveals the page; `401` runs `wipeAll('pageshow')` and `location.replace('/login')`; a network error leaves it hidden and retries once, then reloads;
- it also compares the binding with the stored one and wipes locally on a mismatch. *Status: the binding comparison is not built yet. Today the guard shows a restored page after any `204`, so if the page of person A is restored while person B is signed in, B sees A's page; a change of the signed-in person is not noticed until the page binding of a later change exists.*

Without the synchronous hide, the safety would depend on the engine and on the round trip (40 ms to seconds on the tunnel).

#### 5.3 Mechanism: option D in detail

**Layers.** (1) A memory map in the page. (2) Write-through to `sessionStorage` under one prefix (`oa.rc.v1:`), written only when the page has a binding. (3) Two `BroadcastChannel`s with separate jobs: `oa-session` carries privacy messages (`wipe`, borrowing `get` and `put`, the node clipboard, `invalidate`) and belongs to `static/js/session-bus.js`; `oa-events` carries the relayed server events of ADR-193 and has one owner, `static/js/events/channel.js`, which reuses the binding check of `session-bus.js` instead of copying it. They are kept apart so the event relay can never delay or reorder a wipe. Nothing is written to `localStorage` (pure preferences excepted), IndexedDB, the Cache API or a cookie. There is no service worker, and the CSP forbids one (`worker-src 'none'`).

**Page binding** (not the `binding` column of `browser_sessions`, which ties a session to a token and a secret key). Every authenticated HTML page carries `<meta name="oa-binding" content="...">`: the first 22 characters of base64url(HMAC-SHA-256(server secret key, `session_row_id + ":" + person_id`)). The person id comes from the identity resolver, because a distribution may change the person without changing the session. It is one-way, changes with every login and is not a credential; the HttpOnly cookie stays unreadable to script. The cache stores the binding it was filled under (`oa.rc.binding`).

**BREACH.** ADR-188 compresses `no-store` HTML, and the binding is a per-session constant inside it. A compressed response that holds a request-reflected string beside a value that stays equal across responses lets an attacker who can inject text and watch sizes guess the value. Rule: **the meta value is masked per response**: `content = b64url(pad) + "." + b64url(pad XOR binding)` with a fresh random pad per render, and the head script unmasks it. The login page, the only page that reflects request text (`next`), carries no meta. Skipping compression for such pages is rejected: it would switch off the largest wire saving for every authenticated page.

- A tiny blocking script at the top of `<head>`, before any module, compares the two bindings. On a mismatch, or when none is stored, it runs `wipeLocal('binding')` synchronously and stores the new binding. It also registers the `pageshow` guard. Only this script writes `oa.rc.binding`; a wipe removes the key.
- **Open mode.** With no `api_token` there is no session row (`security.py`: `access` is `open`) and the server renders no meta. The head script sets `window.__oaMemoryOnly = true`. This applies to **the data cache only**: it never touches `sessionStorage`, and borrowing over `oa-session` is off. The other session-class keys keep their ordinary `sessionStorage` behaviour and are **not** wiped on page load: with no login there is no identity to protect, and wiping them would forget the open groups and the last pipeline on every navigation (the default e2e server is open mode). The cost is a cold data cache per page in open mode.
- `sessionStorage` is synchronous, so the check finishes before the first render and before any module can read a value.

**Entries.** `{etag, headers, storedAt, body}` per resource key; `headers` is the allowlist of ADR-190 (`x-total-count`); the key includes the language. Hard TTL of 8 h (an older entry is treated as absent and dropped on read). 256 KB per entry, 2 MB in all, least recently used out; anything over goes to memory only. On `QuotaExceededError` the layer drops to memory only without error. Writes are batched into idle time and flushed on `pagehide`.

**Tombstone.** `wipe` sets a module-level `dead = true`. `put`, the idle flush, the `pagehide` flush and a borrow answer all check it and write nothing while it is set. Only a page load with a fresh binding clears it (a new module instance). A fetch that started before the 401 and resolves afterwards cannot refill the store, and a batched write queued before the wipe is dropped, not delayed.

**Identity on every channel message.** Every message on `oa-session` and `oa-events` is `{v:1, b:<page binding>, type, ...}`. The receiver drops a message whose `b` differs from its own binding, and a message without `b`. A tab in open mode neither sends nor answers. A tab that learned of a 401 stops answering `get`. A `wipe` with a foreign binding is ignored: a stale tab of identity X must not wipe the tabs of identity Y. A wipe of one identity reaches exactly the tabs of that identity.

**Borrowing.** A new tab asks `{type:'get', key, etag?}`; the first tab of the same binding that has it answers with the entry (structured clone, memory to memory, never persisted by the channel). The asker waits at most 50 ms, then asks the network. It always revalidates with `If-None-Match`, so a borrowed copy never looks newer than the server.

**Node clipboard.** A `session` key in `sessionStorage` (per tab). Copy writes the tab's storage and posts `{type:'clip', b, payload}` on `oa-session`; other tabs of the same binding store it; a new tab asks `{type:'clip-get'}` on open. The payload is capped at 256 KB; a larger copy stays in its tab. Content never enters `localStorage`.

**No secrets.** Tokens, passwords and the session cookie value are never written by script. The login page runs no script besides the theme and `wipeLocal('login-page')`. The password manager may store the API token (5.5).

**Fallbacks.** Storage blocked or throwing: memory only. `BroadcastChannel` missing: no borrowing and no clipboard sharing; the wipe still happens through the binding check on the next page load and the 401 path still redirects. Web Crypto is not used in this decision.

#### 5.4 Logout, expiry and identity change

**Two wipe functions** in `static/js/wipe.js`, both on the registry of `static/js/storage.js`:

| Function | Does | Callers | Broadcasts |
|---|---|---|---|
| `wipeLocal(reason)` | clears the memory map, removes all session keys and the binding key, sets the tombstone, closes the own event stream | the login page, the head script (binding mismatch, open mode), receivers of a broadcast `wipe` | no |
| `wipeAll(reason)` | `wipeLocal`, posts `{type:'wipe', b}` on `oa-session`, then `location.replace('/login')` | the logout submit handler, `http.js` on any 401, the session ping on 401, the `pageshow` guard on 401 | yes |

The login page must never broadcast: opening `/login` in a second tab (an old link, the SSO bounce, the `?next=` redirect of an expired tab) would otherwise throw every valid tab out. A receiver of a `wipe` with its own binding runs `wipeLocal` and `location.replace('/login')`.

**Detection without a user action.**

- `GET /api/session` returns `204` or `401` (`no-store`; in an open-mode instance always `204`). It is served **outside the access gate** and reads the session read-only through `usable(session_id)`, so it never refreshes `last_seen_at` (ADR-193 5.4 defines both). Neither the visible-again ping nor the heartbeat ever renews the session: the ping is a read-only check and never writes `last_seen_at`. The router `session-check` that serves it is `locked` (ADR-131): no layout of an installation can hide or replace it, because a page that cannot ask would never learn that its session has ended and would keep what it shows.
- Event stream `onClosed` (empty on six pages today) and `visibilitychange` to visible call it. A `401` runs `wipeAll`. *Status: built. `connectEvents` asks once per connection when it closes for good (not per caller) and on `visibilitychange` to visible, through `checkSession` of `static/js/wipe.js` (one question in flight; a network error is no answer and changes nothing). The `pageshow` guard is in `static/js/theme.js`, the blocking script of the head, so it adds no request. `wipeAll` of the page goes to `/login?next=<path>` (the path only, as `http.js` always did), not to the bare `/login`: the person comes back to where they were. A stream that the browser closed for good while the session is valid (one refused reconnect closes an `EventSource` for good) is opened again after a pause of 3 s, doubling up to 60 s, one attempt at a time for all callers; a `401` at any attempt signs the tab out, and the "Live updates stopped" notice shows only while the stream is down. The `pageshow` guard gives each question 5 s; an unanswered one counts as a network error (a second try, then a reload). What is still to come: the binding check (until then neither the `pageshow` guard nor anything else notices that another person signed in), the channel between tabs (`wipeAll` tells no other tab yet) and the client data cache.*
- **The server closes the event stream of a revoked or expired session** (ADR-193 5.4): a read-only `SessionService.usable(session_id)` that re-reads the row on every call, is true when the request has no session cookie, writes nothing, and runs at each heartbeat and, as a clock check, when an event is yielded: a revoked session ends the stream within 15 s when the stream is quiet and the check answers (under 30 s when it is busy). A check that raises is not an answer: the stream stays open until it has failed three times in a row, so the stream of a revoked session ends after at most 45 s when it is quiet and every check raises (30 s for one raise and then an answer false), and under 90 s when it is busy (under 60 s); see the update of ADR-193 section 5.4.

**Storage classes.** `static/js/storage.js` becomes a registry. Every key is declared with a class:

- `pref` (`localStorage`, survives logout): theme, sidebar, card navigation, answer rail, the management view, sort and step options, and the language (`oa_lang` cookie).
- `session` (`sessionStorage`; wiped on logout, a 401 and a binding mismatch; in open mode kept as in 5.3): `oa-node-clipboard`, `oa-board-groups` (user-defined group names), `oa-last-pipeline`, `oa-dry-run-card-*`, `oa-nav-section`, the assistant keys, every `oa.rc.*` key.

Keys that moved from `localStorage` to `session` are cleaned up: at the first load after the upgrade, `theme.js` removes every name of the class `session` from `localStorage` (old copies of the clipboard, board groups, last pipeline and dry-run cards), on every page, and a wipe does the same; the registry is the only list. The owner's rule is that only preferences survive a logout, so the wipe and the cleanup at load also remove every key of the application's own name space (names starting with `oa-`, `oa.` or `openartifact-`) that the registry does not name as a preference, in `localStorage` and `sessionStorage`; that covers keys an older version wrote. A name outside that name space belongs to another application on the same origin and is never touched. The two guards are different: the source scan keeps new code from writing an unregistered key, the name space is what cleans what is already stored in a browser. (At load, a registered session key of `sessionStorage` stays, so a reload of the tab keeps what the tab made.)

A test fails if a literal key in `static/js` is not registered, and if a session key is read from or written to `localStorage`. The registry names what survives and the name space bounds what a wipe removes, so a new unregistered key is a test failure and, if one gets through, still not a leak that outlives a logout. **Direct storage users that must go through the registry:** `assistant/chat.js`, `assistant/panel.js`, `assistant/dock.js`, `assistant/early.js` (a classic script), `assistant/ui-context.js`, `nav-section.js` and `theme.js` (`storage.js` is the guarded `localStorage` wrapper that `editor/clipboard.js` and `editor/dry-run-model.js` already use; it moves behind the registry too). A source scan asserts every `sessionStorage` and `localStorage` access under `static/js` goes through the registry or is on a named allowlist with a reason.

**Clear-Site-Data.** `POST /logout` answers `Clear-Site-Data: "cache"` and nothing else. `"cache"` purges the HTTP cache of the origin, which also removes entries written before this ADR. The cost is a one-time re-download of the static assets after a logout (a few MB, immutable); logout is rare. `"storage"` is not sent (the preferences survive by decision); `"cookies"` is not sent (it would delete `oa_lang`; the session cookie is deleted by the existing `delete_cookie`). Not all browsers honour it (Safari does not), it is ignored outside a secure context, and it acts by site, so on `localhost` it can purge the cache of other localhost apps. The header is therefore a second layer on top of the JS wipe. Whether it is honoured on the `303` of the logout is tested in Chromium before it is relied on. There is no `oa_prefs` cookie.

#### 5.5 Session cookie and identity-provider logout (owner decisions)

**Status: implemented.** The session cookie, `session_cookie_persistent`, `sso_logout_url`, the `id_token_hint` column (migration 0113) and the provider redirect are in place; the login page notice for a local-only SSO sign-out is `/login?signed_out=sso`. The `client_id` parameter is sent too, as the specification allows. A discovery document without `end_session_endpoint` falls back to `sso_logout_url`.

**Session cookie.** By default the login session ends when the browser closes.

- `_session_response` (`web/routes.py:401`) omits `max_age` and `Expires` in the default mode. The cookie stays HttpOnly, SameSite=strict, Secure on https.
- A setting `session_cookie_persistent` (default `false`) opts back into today's persistent cookie (`max_age=sessions.max_age_seconds`, 30 days by `session_max_days`, `config.py:99`).
- The server limits stay as upper bounds in both modes: `session_max_days` and `session_idle_minutes` (`config.py:99-100`, default 7 days idle, checked in `sessions.py`). The settings page and the configuration guide describe both and the trade-off.
- Honest limit: "continue where you left off" (Chromium) and session restore (Firefox) restore session cookies. The default cookie does not defeat them; only a low idle limit set by the operator bounds that case. The guide says so, with a recommended value.

**Identity-provider logout.** An openArtifact logout also ends the Authelia session when the login was by SSO.

1. `Discovery` (`oidc.py:53`) gains `end_session_endpoint: str | None`, read in `discover` with the same origin check as the other endpoints (`required=False`).
2. At SSO login the id token is checked and then dropped (`finish`). It is kept **on the server only**: a new nullable column `id_token_hint` on `browser_sessions`, written by `_session_response`, never sent to the browser, never logged, never in an audit entry, deleted with the row. A migration adds the column.
3. `POST /logout` revokes the row, reads the hint from the row **before** it is revoked, deletes the cookies and answers `303`. For an SSO session with an `end_session_endpoint` the target is `end_session_endpoint?id_token_hint=...&post_logout_redirect_uri=<origin>/login&client_id=...`. The hint travels in the URL to the provider, as the specification requires. The response is `no-store`.
4. If discovery offers no `end_session_endpoint`, a configurable `sso_logout_url` (an absolute http(s) URL) is used. If neither exists, the logout is local and the login page says, in the active language, that the single sign-on session may still be active.
5. A token login has no id token and ends locally.
6. The provider must have `post_logout_redirect_uri` registered; the guide lists this for Authelia.

**What survives a logout:** only pure preferences. **Token in the password manager:** allowed. The login form keeps `autocomplete="current-password"`; the guide states that a saved token gives whoever uses that browser profile the admin token, and recommends not saving it on a shared machine.

#### 5.6 Honest limits

1. A valid session cookie: whoever can use the browser logged in sees what the user sees. 5.5 bounds this to the browser's lifetime, not to a restore feature.
2. `sessionStorage` is not encrypted. It is dropped on a normal close but restored by session restore and crash recovery, and then sits unencrypted in the profile until the next wipe (binding mismatch, TTL, login page, logout). There is no encryption at rest, because the client cache lives only in memory and `sessionStorage`.
3. **Other tabs after logout.** `sessionStorage` is per tab. A logout in tab A reaches tab B only over `oa-session`, which needs B's JavaScript to run. A frozen, discarded or bfcached tab, or a tab in "recently closed", keeps its copy until it loads again (head script: binding mismatch, `wipeLocal`) or the browser drops it. Accepted and documented.
4. A running tab, devtools, extensions, malware, a successful XSS (CSP and `SameSite=strict` reduce it, they do not remove it).
5. **History and tab titles.** `document.title` carries graph and agent names, and the history keeps titles; search text is in URLs. Decided: tab titles keep names, and the guide says they appear in the browser history and survive a logout. One change: `AccessGate` copies path and query into `/login?next=`, which lands in the address bar, the history and the hidden `next` field. The query string is stripped there; `next` keeps the path only. *(Amended on 2026-12-20: see the update at the end, `next` keeps the listed parameters too.)*
6. Browser features outside our control: the password manager, tab thumbnails, OS swap and crash dumps; downloads, exports and the Copy button, which put content on disk or on the OS clipboard by the user's own action and survive a logout. If OS notifications are ever added, their text must not carry content.
7. `Clear-Site-Data` is not universal. The JS wipe on the login page is the guaranteed layer, and it runs only when the login page is visited.
8. `no-store` does not remove what an earlier version already wrote; the one-time `"cache"` purge on the first logout does, and a documented manual step (clear browsing data) covers a profile that never logs out.
9. Identity binding stops cross-session reuse of cache entries in this browser. It does not protect data across profiles; each profile starts empty.
10. **`localhost` shares cookies across ports.** The owner reaches the app on `http://localhost:2909`. Cookies are not isolated by port, so `oa_session` is sent to every other localhost server in the same browser, `SameSite=strict` treats ports as one site, and `Clear-Site-Data "cache"` acts by site. The `__Host-` prefix needs https. Documented in the guide. One line of hardening is added: the CSP gets `worker-src 'none'`, which removes the service-worker class of attack for an XSS.
11. Dictionary containers served as static files must hold no database-sourced strings (`i18n.messages` is file-based today); a test keeps it so.
12. Not verified: Firefox and Safari, https with `Secure`, the real Authelia flow and its `end_session_endpoint`, `Clear-Site-Data` on a `303`. The implementation verifies them, and the audit scripts stay as regression probes.

#### 5.7 Tests that guard it

Deterministic: no sleeps; controlled clocks and `asyncio.Event`s on the server; `page.route` holds on the client.

| # | Test | Guards |
|---|---|---|
| T1 | Header matrix generated from `app.routes`: for every route, authenticated and not, plus 401, 403, 404, 422, the unhandled 500 (`debug` on and off, through `HeaderPolicy.headers()`), a `304`, a redirect, the event stream and a download, plus a `404` under `/static`, a path-traversal attempt under `/static` (both `no-store`) and a real file under `/static/<build>/` (`public, max-age=31536000, immutable`): exactly one `Cache-Control` and it is `no-store`. For `/static/<build>/` (including `i18n` and `catalogue`) `public, max-age=31536000, immutable`; no other path may carry `public` or `immutable`. An upstream `no-cache` or the stream's own value comes out as exactly one `no-store` | the header rule; a new route is covered automatically |
| T2 | Every file under the immutable prefix is byte-identical for two users and holds no card or user-defined text of a seeded database; the dictionary and catalogue hold no database-sourced string | public only |
| T3 | Fresh Chromium context, login page only: spies on `Storage.setItem`, `indexedDB.open`, `caches.open`, `document.cookie`, `navigator.serviceWorker.register` record nothing; no `/api` request; storage empty. Plus the source scan of 5.4 | nothing before auth |
| T4 | e2e: login, visit board, editor, settings with a sentinel card title; after each page storage holds no sentinel; every key is in the registry; no `Set-Cookie` names `oa_prefs`. Open mode: the data cache never touches `sessionStorage`, while a board group or the last pipeline set on one page is still there on the next | content outside the cache; open mode |
| T5 | `POST /logout` answers `Clear-Site-Data` exactly `"cache"` and `no-store`, on the `303` and on the failure path; no other response carries it; an e2e in Chromium shows the HTTP cache purged. Single tab: storage holds only `pref` keys after logout (the theme survives), Back shows only the login page. Two tabs: the second navigates to `/login` and its DOM holds no sentinel | logout |
| T6 | Server unit and e2e: revoke the session row while an event stream is open. Idle: with a controlled heartbeat the stream ends at the next tick. Busy: with the clock injected past 15 s, the next yielded event ends it. A revoke made **after** the stream opened is seen (the row is re-read each call); token and open mode are always usable. **`last_seen_at` is unchanged** after a heartbeat check and after `GET /api/session` (read before and after with a controlled clock past the one-minute write threshold), so an idle open tab still reaches the idle limit. The idle tab calls `/api/session`, gets `401` and leaves the data, also when hidden and made visible. Expiry and the idle limit end the stream the same way. **A check that raises** (the row cannot be read) is no answer: the stream stays open and the check is asked again at the next occasion; three failures in a row end it, one answer resets the count, and an answer false ends it at once (unit, injected clock and check: `tests/test_event_stream_check.py`). The revoked session keeps listening for at most `CHECK_FAILURES_BEFORE_END` times the heartbeat (45 s) when every check raises and the stream is quiet, 2 heartbeats (30 s) for one raise and then false, 1 (15 s) for false; a busy stream under twice that (90, 60, 30 s), as the update of ADR-193 section 5.4 computes | expiry |
| T7 | Seed `oa.rc.*` sentinels under binding X, log in again (binding Y): before the first module runs the sentinels are gone; a spy on the cache read proves no read happened first; script order is asserted by parsing the HTML. Unit: the same session id with another person id gives another binding | identity change |
| T8 | Persistent Chromium context, login, visit pages with a sentinel, close: the profile's `Cache_Data` bytes contain no sentinel; offline `fetch(url, {cache:'only-if-cached'})` fails for HTML and every `/api` URL while static assets are found | disk cache |
| T9 | Default login sets no `Max-Age` and no `Expires` (token and SSO); with `session_cookie_persistent` it sets `Max-Age` of `session_max_days`; the server rejects a session past the idle or absolute limit with a controlled clock | session cookie |
| T10 | A message with a foreign or missing binding is ignored by `get`, `put`, `clip` and `wipe`; a tab that learned of a 401 does not answer `get`; a stale tab of a revoked session does not feed a new login; an open-mode tab neither sends nor answers | bus identity |
| T11 | Static lint: no `localStorage.setItem` or `sessionStorage.setItem` outside `storage.js`; no key literal outside the registry; no session key in `localStorage`; no use of `Authorization`; after a full flow all storage is searched for the token and the cookie value | no secrets |
| T12 | `pageshow`: a persisted page hides the document synchronously (`hidden` asserted before the ping resolves, with the ping held by `page.route`); `204` reveals; `401` wipes and goes to `/login`; a network error stays hidden; a binding mismatch wipes; the handler is in the head script, asserted by parsing the HTML | bfcache |
| T13 | Cache store: TTL expiry, 256 KB limit, 2 MB LRU, quota error falls back to memory, no write before `init` of an authenticated page; tombstone: `put`, the idle flush, the `pagehide` flush and a borrow answer after a wipe write nothing, the binding key is rewritten by nothing but the head script, a fetch resolving after a 401 does not refill | cache module |
| T14 | `wipeLocal` versus `wipeAll`: open `/login` in tab B while A is logged in: A keeps its data and session; logout in A: B is wiped and redirected; the login page, the head script and a binding mismatch never post on `oa-session` (spy) | wipe scope |
| T15 | Clipboard: a copy in tab A is pasteable in a new tab B over `oa-session`; the key is in `sessionStorage` only; a payload of another binding is ignored; the clipboard, board groups, last pipeline and dry-run card are wiped on logout, a 401 and identity change | session data |
| T16 | Every policy of `HeaderPolicy` (page and docs) contains `worker-src 'none'`; `navigator.serviceWorker.register` is refused | CSP |
| T17 | The `AccessGate` redirect keeps the path and drops the query in `/login?next=`; `safe_next` still refuses open redirects. *(Amended on 2026-12-20: see the update at the end, the listed parameters are kept.)* | URLs |
| T18 | OIDC logout with a fake provider: discovery with `end_session_endpoint` gives a `303` to it with `id_token_hint`, `post_logout_redirect_uri`, `client_id`; without it the configured `sso_logout_url`; with neither the logout is local and the login page shows the notice; a token login ends locally. The hint is never in a cookie, body, log line or audit entry (a log capture searches), and the row is gone after logout | SSO logout |
| T19 | The login form keeps `autocomplete="current-password"`; the guide contains the note (docs lint) | password manager |
| T20 | BREACH: two renders of one session give different `oa-binding` values that unmask to the same binding; the login page carries no meta; a source scan lists the templates that reflect request input and none holds the meta | compression |

### 6. Consequences

**Easier:** one rule for server responses (default `no-store`, public static the only exception, in the function the 500 handler shares); one place that wipes and one that declares storage; a cache with a clear lifetime that the performance work can rely on; a guard test for every rule.

**Harder or lost:**

- bfcache for back and forward (re-load instead, cheap with the cache);
- a re-download of static assets after a logout;
- the node clipboard no longer persists across browser restarts, and the open board groups, the last pipeline and the dry-run card are forgotten at the end of a browser session or tab;
- the login ends with the browser (a re-login per browser start, one redirect with SSO);
- open mode has no persistent client data cache (its other session keys behave as today);
- every new storage key must be classified.
- a literal secret typed into a node setting is copied with the node into the session clipboard (`oa-node-clipboard`); it is in the session class, so a logout and a 401 wipe it, but until then it is readable in that tab's `sessionStorage`;
- the tests of a restored page dispatch a synthetic `pageshow` with `persisted: true`, because Chromium does not keep a `no-store` page in its back/forward cache, so no real restore can be driven.

**Measured cost of the lost back/forward cache.** In Chromium 159, `no-store` on the document or on a `fetch` makes a page ineligible for the back/forward cache (the blocking reasons are `MainResourceHasCacheControlNoStore` and `JsNetworkRequestReceivedCacheControlNoStoreResource`). Measured on a copy of real data, a back navigation of the board goes from about 50 ms (restored) to about 370 ms locally and about 660 ms over a 40 ms, 150 KB/s link. The privacy requirement of the owner wins: no page data may stay in the browser's disk cache, which `no-cache` would allow and a back navigation after a browser restart would show. The cost is reduced by making a reload as cheap as a warm load. To be revisited when Chromium admits `no-store` pages to the back/forward cache and evicts them on a cookie change.

**Not decided:** encryption at rest (it protects only "profile read, cookie already gone"); the leader-tab design (ADR-193), to which the wipe of this ADR applies.

## Update (2026-12-20): `next` keeps the parameters that name a place

Risk 5 above says the query string is stripped from `/login?next=` and `next` keeps the path only. That also dropped the target of the application's own links to a card (`/?artifact=12`, with `&tab=history` or `&workbench=<file id>`): a person who followed one while signed out, or whose session had expired, landed on the bare board. Now `next` keeps the path and, of the query, only the parameters that name a place of the application and whose value cannot hold free text: an allow-list by name, each with a strict pattern for its whole value (`artifact`: digits, at most nine; `tab`: lowercase letters and hyphens, starting with a letter, at most 32; `workbench`: the form of the file ids the application makes, a UUID). A parameter not on the list, or whose value does not match, is dropped as every parameter was: search text and anything typed never reaches `/login`. The first value of a name counts, the kept values are encoded again when `next` is built, and `safe_next` still refuses everything that is not a path of this application (no scheme, no host, no leading `//`, no backslash, no control character). The list is written once on the server (`NEXT_QUERY` in `security.py`, beside `safe_next`) and applied by the gate, and once in the browser (`NEXT_QUERY` and `signInTarget` in `static/js/http.js`, used by the 401 path); `tests/test_sign_in_target_contract.py` compares the two lists and what each makes of the same addresses.

Row T17 of the tests above is amended by the same change. It now reads: The `AccessGate` redirect keeps the path and, of the query, only the listed parameters with a value of their pattern (`/?artifact=12&tab=history` is kept; `q=secret`, `artifact=12%26next%3Dhttps://evil.example` and `artifact=<script>` are dropped, and no encoded `&`, `#`, `?`, `%0d%0a` or second `next` leaves `next`); the same list in `http.js` for a `401` of a page with a card open by its link; the login form, the single sign-on start and callback and the token sign-in carry `next` unchanged to `/?artifact=<n>`; `safe_next` still refuses open redirects.
