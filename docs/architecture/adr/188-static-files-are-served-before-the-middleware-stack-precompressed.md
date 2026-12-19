# ADR-188: Static files are served before the middleware stack, precompressed; pages and JSON are gzipped

**Status:** Accepted  
**Date:** 2026-12-19  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-011](011-board-interactions-sse-and-pointer-dnd.md) (the update "compression and protocol are the gateway's": the application now compresses itself)  
**Amended by:** —  
**Implemented in:** `openartifact/web/static_fast.py`, `openartifact/web/compression.py`, `openartifact/http_stack.py` (the middleware `compression`), `openartifact/app.py`, `tests/test_static_fast.py`  
**Affected chapters:** guide [reverse proxy](../../guides/reverse-proxy.md)

### 1. Title

How are the 200 static files of a page served fast, and how do bytes shrink without a proxy?

### 2. Context

Measured on a copy of the live data (performance initiative, 2026-12-19):

- A static file went through the route matching and four middleware layers of the single event loop: about 2.54 ms a file. A probe that handed `/static/` straight to the mount took 1.07 ms, cut the cold ready time of the board from 942 to 702 ms, of the editor from 931 to 690 ms, and an API wave during five static streams from 1829 to 1108 ms.
- Nothing was compressed: the scripts of the board are 1211 KB (415 KB gzip), its page 377 KB (72 KB gzip). The owner reaches the application through an SSH tunnel at about 150 KB/s, where there is no proxy to compress and bytes decide.

### 3. Decision

1. **A request for a fingerprinted file is answered before the middleware stack.** `StaticFirstApp` (a `FastAPI`) asks `StaticFirst` before Starlette builds the stack and matches routes. `StaticIndex` reads the static directories once at start (the first directory that has a path wins, a link out of its directory is no entry). The URL is a key of that dictionary and never a file path, so `..`, `%2e%2e` or an absolute path is no entry and cannot leave a directory. A request that is not an exact hit goes the usual way and is answered as before: a file the index lacks (404), another build or the plain URL (`no-cache`), a range request, a method other than `GET` and `HEAD`. In development (`OPENARTIFACT_DEBUG`) files change after the build was read, so the fast path is off and the mount serves from disk.
2. **The answer keeps the policy of the mount:** `Cache-Control: public, max-age=31536000, immutable`, an ETag (a hash of the content, one for each encoding: `"x"` and `"x-gzip"`), `If-None-Match` answered with `304`, the type of the file (the charset rule of Starlette's `FileResponse`), `HEAD` without a body. `Last-Modified` is left out: the build is part of the URL and the ETag validates.
3. **Parity with the middleware.** Of the layers of the stack, only two do anything for a `GET` of a static file, and both stay in front of the fast path: `SecurityHeaders` (CSP, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `X-Frame-Options`, `Strict-Transport-Security` over HTTPS) and `HostCheck` (`400` for a foreign `Host`; static files stay answered under an allowed host only, as before). They are pure ASGI wrappers around the responder, the same classes and settings as the stack. The others have nothing to do here: `BodyLimit` and `CrossSiteGuard` look at bodies and unsafe methods, `AccessGate` leaves `/static/` open (`OPEN_PREFIXES`), `InEffect` reads limits no static file uses, `AuditTrail` audits writes of the API. `tests/test_static_fast.py` compares the headers with those of an answer through the stack.
4. **Static text is gzipped once.** At start each text file (`text/*`, JSON, JavaScript, XML, SVG) of 256 bytes and more is compressed with the standard library (`gzip`, level 9, `mtime=0` so the bytes are reproducible) and kept in memory next to the file, when it is smaller. The answer carries `Vary: Accept-Encoding` and is the gzip for a client that accepts it (`gzip` named or `*`, not `q=0`), else the identity file. The cost is the memory of the static files (about 4 MB and their gzip) and a start that takes a little longer; there is no new dependency.
5. **Pages and JSON are gzipped by a middleware** (`CompressResponses`, a subclass of Starlette's `GZipMiddleware`, a contribution to the slot `http.middleware` at order 150, right inside the security headers (the audit trail stays innermost)). Starlette's middleware was read for the event stream: it never compresses `text/event-stream` (its default exclusion list), nor a response with a `Content-Encoding`, nor a `206`, and it compresses a body of 128 KiB and more in a worker thread. The subclass narrows it to `GET` and `HEAD`, to `text/html`, `application/json` and `+json`, from 1 KiB, at level 6, and not for `Cache-Control: no-transform`. A strong ETag becomes weak (`W/`) only when the answer is in fact compressed, as its bytes then depend on `Accept-Encoding`; a small answer, a `304` or a type left alone keeps its validator and gets no `Vary`, so every client sees one validator for one body. Other types (images, archives, downloads, the event stream) are sent as they are. `tests/test_static_fast.py` proves that the stream still arrives event by event, unchanged.
6. **BREACH was checked and does not apply.** The attack needs a secret in a compressed answer next to input the attacker can reflect, and the ability to make the victim's browser send authenticated requests again and again. No HTML or JSON answer carries a CSRF token: the session cookie is `SameSite=Strict` and `HttpOnly`, `CrossSiteGuard` refuses foreign writes, and the cookie and the API token never appear in a body (the sign-in page has an empty field the user types the token into). A page of another site cannot make the browser send the session cookie, so it cannot get an authenticated answer to measure. A response that did carry a secret next to reflected input would have to be marked `Cache-Control: no-transform` (not compressed) or mask the secret per response; this is the rule for a future change.
7. **The proxy stays optional.** A proxy that terminates TLS may serve HTTP/2 (browsers speak HTTP/2 only over TLS, there is no h2c in them) and may compress too; one that compresses again does no harm, an answer that has a `Content-Encoding` is left alone by it. Over the SSH tunnel to the application, the application's own compression is what counts.

### 4. Consequences

- **Middleware contributed by other distributions through the slot `http.middleware` does not see requests for fingerprinted static files.** These files are public and immutable, so they are served before the stack, and only `SecurityHeaders` and `HostCheck` wrap them. A distribution that needs to see or change them (a header, an audit, a limit) cannot do it with a middleware; it has to serve its own files under another prefix (its own route, which goes through the stack) or turn the fast path off with `OPENARTIFACT_DEBUG` (development only). Everything else, the plain URL included, still goes through the stack.
- The cold start of every page gains the 1.5 ms a file of the stack and, as the loop is shared, the API requests during the load wait less.
- A first load moves about a third of the bytes for the scripts and styles and about a fifth for the page and large JSON.
- A file added to the static directories after the start is not served by the fast path (the build was read at the start as well: it would not have its URL). The mount still serves it under the plain URL.
- A distribution's static directory is indexed like the first one: its files are in memory.
- A new middleware layer that changes headers of every answer (a header a static file should get too) has to be added in front of the responder in `app.py`; the test of the header parity names the ones it compares.
