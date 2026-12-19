# Run behind a reverse proxy

For use beyond one machine, put a TLS-terminating proxy in front of the container and keep the
container's port on the loopback or a private network (`OPENARTIFACT_BIND=127.0.0.1`, the default).
The application checks several things that a proxy can break; this guide lists what it must do. To reach an instance from the network the operator
either publishes the port deliberately (`OPENARTIFACT_BIND`) or, better, puts this proxy in front and secures it there. A native start listens on
`127.0.0.1` by default; a proxy on the same machine reaches it, another machine needs `OPENARTIFACT_HOST` set explicitly.

## Requirements on the proxy

| Requirement | Why |
|-------------|-----|
| **Pass the original `Host` header** (nginx: `proxy_set_header Host $host;`) | The cross-site guard compares the browser's `Origin` with `Host` on every unsafe request; with a rewritten `Host` every write from the browser fails with `403`. `OPENARTIFACT_ALLOWED_HOSTS` is checked against it too. |
| **Send `X-Forwarded-Proto`** and set `FORWARDED_ALLOW_IPS` | uvicorn trusts forwarded headers only from the addresses in `FORWARDED_ALLOW_IPS` (default `127.0.0.1`). From another container the application would see `http` and issue the session cookie without `Secure`. |
| **Do not buffer the event stream** | `GET /api/events` is a server-sent event stream (board, run and `execution.*` events, a `: ping` comment every 15 s); buffering delays live updates, and a read timeout shorter than 15 s would cut it. The application already sends `X-Accel-Buffering: no`. |
| **Allow request bodies of at least 8 MiB** | The application's own cap is `OPENARTIFACT_MAX_REQUEST_BYTES` (default 8 MiB, `413`: ten texts of the default content length, 100,000 characters, of the widest UTF-8 are 4 MB). nginx's default `client_max_body_size` is 1 MiB; set it to match, or nginx refuses a long request before the application sees it. |
| **Do not remove security headers** | The application sends CSP, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy` and, over HTTPS, `Strict-Transport-Security`. |
| **Terminate TLS** | The cookie is only `Secure` over HTTPS, and the token travels in clear text otherwise. |
| **Speak HTTP/2 (or HTTP/3) to the browser and keep connections alive** (optional) | A page loads about 200 files on a first visit. Over HTTP/1.1 the browser asks for six at a time, so every round trip of the network is paid about thirty times. See [Speed](#speed-what-the-proxy-should-do). |
| **Compress text answers** (optional: brotli or zstd) | The application gzips static scripts and styles, pages and JSON itself ([ADR-188](../architecture/adr/188-static-files-are-served-before-the-middleware-stack-precompressed.md)); a proxy that adds brotli gains a little more, one that compresses again does no harm (an answer with a `Content-Encoding` is left alone). Never compress `text/event-stream`. |
| **Pass the cache headers through unchanged** | Files under `/static/<build>/` are sent with `Cache-Control: public, max-age=31536000, immutable`, every other answer is `no-store`. Do not add `expires` or `Cache-Control` of your own. |

## Settings in `deploy/.env`

```ini
OPENARTIFACT_API_TOKEN=<openssl rand -hex 32>
OPENARTIFACT_SECRET_KEY=<another openssl rand -hex 32>
OPENARTIFACT_ALLOWED_HOSTS=oa.example.com
OPENARTIFACT_COOKIE_SECURE=true
FORWARDED_ALLOW_IPS=<address the proxy connects from>
```

`OPENARTIFACT_COOKIE_SECURE=true` makes the cookie `Secure` (name `__Host-oa_session`) whatever the proxy
tells uvicorn, and the application then also sends `Strict-Transport-Security: max-age=31536000`. With
`auto` the cookie follows the request scheme, which needs `FORWARDED_ALLOW_IPS` to be right. Use `true`
when the proxy is the only way in: it is the safer of the two. `/health` stays reachable under any `Host`
header, so the container's health check keeps working with `ALLOWED_HOSTS` set.

For a proxy on the same host, the container is published on `127.0.0.1:2909`; the proxy's address as seen
by the container is the Docker bridge gateway (`docker network inspect deploy_default` shows it), or
`*` if nothing but the proxy can reach the port.

## nginx

```nginx
# in the http { } block (or a file of conf.d): compression of text answers
gzip on;
gzip_comp_level 5;
gzip_min_length 1024;
gzip_proxied any;                  # the answers come from a proxied upstream
gzip_vary on;
gzip_types text/css text/plain text/javascript application/javascript application/json image/svg+xml;
# text/html is always compressed once gzip is on; text/event-stream is not listed, and must stay out
# brotli (module ngx_brotli, not part of nginx itself): brotli on; brotli_comp_level 5; brotli_types <the same list>;

server {
    listen 443 ssl http2;          # nginx 1.25.1 and later: listen 443 ssl; http2 on;
    server_name oa.example.com;
    # ssl_certificate / ssl_certificate_key ...

    client_max_body_size 1m;

    location / {
        proxy_pass http://127.0.0.1:2909;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Connection "";
        proxy_buffering off;        # keeps /api/events live
        proxy_read_timeout 1h;
    }
}
```

The application sends `X-Accel-Buffering: no` on the event stream and nginx obeys it, so `proxy_buffering off` is the second line of defence
rather than the only one; keep it, other proxies do not know the header. nginx makes the `ETag` of a compressed answer weak (`W/"..."`) and
`If-None-Match` still gets its `304`. HTTP/3 (`listen 443 quic reuseport;` plus an `Alt-Svc` header) needs nginx 1.25 built with QUIC; it was not tried for this guide.

HSTS comes from the application whenever the request is https (always with `OPENARTIFACT_COOKIE_SECURE=true`); do not add a second header.

## Caddy

```caddyfile
oa.example.com {
    @events path /api/events
    handle @events {
        reverse_proxy 127.0.0.1:2909 {
            flush_interval -1      # keeps /api/events live
        }
    }
    handle {
        encode zstd gzip           # Caddy has no brotli encoder of its own
        reverse_proxy 127.0.0.1:2909
    }
}
```

The event stream is kept out of `encode` on purpose. Caddy speaks HTTP/2 and HTTP/3 without a setting.

Caddy keeps the `Host` header and sends `X-Forwarded-Proto` and `X-Forwarded-For`, and obtains the
certificate itself. Its request body limit is unlimited by default; the application's own cap applies.

## Traefik

A file-provider configuration (the dynamic one); the `compress` middleware knows gzip, brotli and zstd and leaves `text/event-stream` alone, which is
written out here so that it stays so. Traefik serves HTTP/2 on a TLS entry point by default.

```yaml
http:
  routers:
    openartifact:
      rule: Host(`oa.example.com`)
      entryPoints: [websecure]
      tls: {}                      # or certResolver: ...
      middlewares: [oa-compress]
      service: openartifact
  middlewares:
    oa-compress:
      compress:
        excludedContentTypes: [text/event-stream]
  services:
    openartifact:
      loadBalancer:
        servers:
          - url: http://127.0.0.1:2909
```

Traefik keeps the `Host` header and sends `X-Forwarded-Proto` and `X-Forwarded-For`. The server's `FORWARDED_ALLOW_IPS` must name the address Traefik
connects from. The Caddy and Traefik snippets follow the documentation of both and were not run for this guide; the nginx one was.

## Speed: what the proxy should do

A first visit to the board or an editor loads about 200 files (about 1.9 MB of scripts, styles, one page and a few answers of the API); after it the
scripts and styles come from the browser's cache for good (`/static/<build>/...`), and only the page and the data are asked for again. What the
proxy adds:

- **HTTP/2** lets the browser ask for all files at once over one connection. Without it the browser opens six connections and each file waits for a free one.
- **Compression** shrinks the text to about 30 % (gzip) or 27 % (brotli). The application does it itself now (gzip), so it is no longer a reason for a proxy; brotli in the proxy adds a few percent.
- **Keep-alive** towards the application (`proxy_http_version 1.1` and an empty `Connection` header in the nginx snippet) saves a connection set-up per request.
- **No buffering of `/api/events`** and a read timeout longer than the 15 seconds between its pings.
- **Caching in the proxy** is not needed, since the browser keeps the versioned files. If you add a cache anyway, cache `/static/<build>/` only and leave
  every other path alone: the page and the API answers are per user and per moment.

Since [ADR-188](../architecture/adr/188-static-files-are-served-before-the-middleware-stack-precompressed.md) the application compresses itself: the files of
`/static/<build>/` are gzipped once at start and answered before the middleware stack, pages and JSON of 1 KiB and more are gzipped per answer, and the
event stream never. Without a proxy, for example through an SSH tunnel, that is all the compression there is. A proxy in front stays optional: it
gives HTTP/2 (a browser speaks HTTP/2 only over TLS, there is no cleartext h2c in browsers, so h2 needs the proxy's certificate and a plain `http://` URL
stays HTTP/1.1), and it need not compress. The table below was measured before the application compressed; read its "no compression" rows as the old behaviour.

Measured with a local copy of a real board (120 cards), the nginx snippet above, a self-signed certificate on loopback, and Chromium that adds 40 ms to every
request (median of 5 loads, until the cards or nodes are in the page; the first load of a fresh browser profile, so the file cache is empty; the last three columns add a 10 Mbit/s link):

| Setup | Board | Action editor | Pipeline editor | Board, 10 Mbit/s | Action editor, 10 Mbit/s | Pipeline editor, 10 Mbit/s |
|-------|------:|--------------:|----------------:|-----------------:|-------------------------:|---------------------------:|
| application directly (HTTP/1.1, no compression) | 1.89 s | 1.90 s | 1.88 s | 2.89 s | 2.42 s | 2.93 s |
| nginx, HTTP/1.1, gzip | 1.89 s | 1.90 s | 1.89 s | 2.41 s | 2.03 s | 1.91 s |
| nginx, HTTP/2, no compression | 0.93 s | 0.92 s | 0.91 s | 2.43 s | 2.38 s | 2.41 s |
| nginx, HTTP/2, gzip | 0.94 s | 0.96 s | 0.92 s | 1.45 s | 1.46 s | 1.41 s |

The first load of the board varied between runs (HTTP/2 without compression 0.93 s and 1.61 s, with gzip 1.45 s and 0.94 s), so read the table as an order
of magnitude. At 40 ms HTTP/2 halves the first load and compression adds little; on a 10 Mbit/s link both gain about the same and they add up. Without
latency on the loopback a proxy changes nothing (about 0.9 s cold, 0.25 to 0.4 s with the files in the cache). Sizes of what a page loads, in kilobytes
(raw, gzip level 6, brotli level 5): board 1919, 556, 520; action editor 1857, 547, 514; pipeline editor 1820, 537, 504. The numbers depend on your link.

## Check it

```bash
curl -sI https://oa.example.com/health                    # 200, any host
curl -sI https://oa.example.com/                          # 303 to /login (token set)
curl -sI -H 'Host: other.example' http://127.0.0.1:2909/  # 400 Invalid host header (ALLOWED_HOSTS set)
```

Compression, protocol and cache headers (the application answers `content-encoding: gzip` and `vary: accept-encoding` for static text and for pages and JSON of 1 KiB and more; the event stream must show none):

```bash
curl -sI -H 'Accept-Encoding: gzip' https://oa.example.com/static/<build>/js/theme.js | grep -iE 'content-encoding|vary|cache-control'
curl -sI -H 'Accept-Encoding: br' https://oa.example.com/ | grep -iE 'content-encoding|vary'      # br when the proxy has a brotli module, else gzip
curl -sI --http2 https://oa.example.com/health | head -1                                         # HTTP/2 200
curl -s -N -m 20 -D - -o /dev/null -H 'Accept-Encoding: gzip' https://oa.example.com/api/events   # with the token: content-type text/event-stream, no content-encoding
```

The versioned files (`/static/<build>/...`; the build is in the page's source) answer `cache-control: public, max-age=31536000, immutable`, the page and the API
`no-store`. A logout (`POST /logout`) also carries `Clear-Site-Data: "cache"`; keep it.

After signing in, the browser's cookie list shows `__Host-oa_session` with `Secure` and `HttpOnly`.

## What is not covered

There is no rate limiting in the application beyond a half-second delay on a wrong token; add it at the
proxy if the instance is reachable from the internet. The application counts the refused sign-ins
(`GET /api/security-events/refusals`, [operations](operations.md#security-events-and-incident-response)), so an alarm can watch them. The application is built for one process: do not
run several containers against the same volume (see the risks in arc42 chapter 11).

Behind the proxy the same rules apply as without it: [Security](security.md) describes what the token
protects and why anyone who may run an Execute Command node effectively operates the server; a published address
instead of a proxy is covered in [Operate the Docker deployment](operations.md#reaching-a-loopback-only-instance-from-another-machine).
The interactive API page `/api/docs` loads its scripts from `cdn.jsdelivr.net`: it stays empty on a host
without internet access, the schema at `/openapi.json` does not need it. `OPENARTIFACT_DOCS_ENABLED=false` switches the page off.

## Single sign-on with Authelia

Besides the API token the sign-in page can offer a button for an OpenID Connect provider (ADR-043). With Authelia
(4.39 or later) add a client to its configuration; the redirect address is the public address of the application plus
`/login/sso/callback`:

```yaml
identity_providers:
  oidc:
    clients:
      - client_id: openartifact
        client_name: OpenArtifact
        client_secret: '$pbkdf2-sha512$...'     # the hash of the secret below
        public: false
        authorization_policy: two_factor
        redirect_uris:
          - https://oa.example.com/login/sso/callback
        scopes: [openid, profile, email, groups]
        token_endpoint_auth_method: client_secret_basic
```

and in `deploy/.env`:

```ini
OPENARTIFACT_OIDC_ISSUER=https://auth.example.com
OPENARTIFACT_OIDC_CLIENT_ID=openartifact
OPENARTIFACT_OIDC_CLIENT_SECRET=<the plain secret>
OPENARTIFACT_OIDC_ALLOWED_GROUPS=admins          # or ..._EMAILS / ..._USERS
OPENARTIFACT_PUBLIC_URL=https://oa.example.com   # when the redirect address cannot be read from the request
```

The container must reach the issuer's address itself (the application calls the token and key endpoints from the
server side). Authelia keeps the groups and the e-mail address in userinfo; the application reads them there when
the ID token lacks them.
