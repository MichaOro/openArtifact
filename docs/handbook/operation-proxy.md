---
id: operation-proxy
title: Behind a reverse proxy
summary: What a reverse proxy in front of OpenArtifact must pass on, which settings of the application you set for it (allowed hosts, secure cookie, forwarded addresses, public address), a sample for nginx and the messages that show a mistake.
order: 2280
since: 0.1.0
tags: [reverse proxy, nginx, tls, https, host, allowed hosts, cookie, forwarded, event stream, sso]
---

# Behind a reverse proxy

The compose file publishes the application on `127.0.0.1:2909`, which only the machine itself can reach. To use OpenArtifact from other machines the usual way is a **reverse proxy**: a web server that takes the connection from the browser, ends TLS (the encryption of https) and passes the request on to the application. This page lists what the proxy must do and which settings of the application belong to it. It does not describe how to install a proxy.

Keep the application on loopback (`OPENARTIFACT_BIND=127.0.0.1`, the default) and let only the proxy reach it. Set a token first: a published address without one is open to everybody ([Installing and starting](operation-install.md)).

## What the proxy must do

| The proxy must | Why |
|----------------|-----|
| Pass the original `Host` header on (nginx: `proxy_set_header Host $host;`) | The application compares the `Origin` of a browser request with `Host`. With a changed `Host` every change from the browser is refused with `Cross-origin request refused`. `OPENARTIFACT_ALLOWED_HOSTS` is checked against it too. |
| Send `X-Forwarded-Proto` | So that the application knows the browser used https. |
| Not buffer the answer of `/api/events` and keep it open for longer than 15 seconds | It is a stream of live updates. The application sends a comment line (`: ping`) every 15 seconds and the header `X-Accel-Buffering: no`. A buffering proxy delays the updates; a short read timeout cuts the stream. |
| Allow a request body of at least the size the application allows | `OPENARTIFACT_MAX_REQUEST_BYTES` (8 MiB by default). nginx's own limit is 1 MiB by default: raise it to match, or a request over 1 MiB (a long card text, ten long inputs) is refused by nginx before the application sees it. Uploads to the Workbench of a card may be larger; the application allows them up to 15 MiB. |
| Leave the security headers alone | The application sends a content policy, `X-Frame-Options`, `X-Content-Type-Options`, a referrer policy and, over https, `Strict-Transport-Security`. |
| Terminate TLS | The token and the session cookie would travel in clear text otherwise. |

## Settings of the application for it

Put these into the environment of the application (`deploy/.env`) and restart ([The settings of the environment](operation-config.md)).

```ini
OPENARTIFACT_API_TOKEN=<openssl rand -hex 32>
OPENARTIFACT_SECRET_KEY=<another openssl rand -hex 32>
OPENARTIFACT_ALLOWED_HOSTS=oa.example.com
OPENARTIFACT_COOKIE_SECURE=true
FORWARDED_ALLOW_IPS=<the address the proxy connects from>
```

- **`OPENARTIFACT_ALLOWED_HOSTS`**: the host names people use, comma separated; `*.example.org` allows every name under it. Any other `Host` gets `Invalid host header` with status 400. Without the setting, a token lets every host in (the start warns), and without a token only `localhost`, `127.0.0.1` and `[::1]`. `/health` is reachable under any host, so the health check of the container keeps working.
- **`OPENARTIFACT_COOKIE_SECURE`**: `auto` makes the session cookie `Secure` when the request came by https, which needs the next setting to be right. `true` makes it so always, names it `__Host-oa_session` and adds `Strict-Transport-Security: max-age=31536000` to every answer. Behind a proxy that ends TLS use `true`. `false` never.
- **`FORWARDED_ALLOW_IPS`**: not an `OPENARTIFACT_` variable; the server underneath reads it. The headers `X-Forwarded-*` are believed only from the addresses in it. The default is `127.0.0.1,::1`. A proxy in another container connects from another address: name it, or `*` if nothing but the proxy can reach the port. Without it the application sees `http`.
- **`OPENARTIFACT_PUBLIC_URL`**: the public address (`https://oa.example.com`). Needed for single sign-on when the address of the redirect cannot be taken from the request. The sign-in provider must list `<address>/login/sso/callback`.

For a proxy on the same host the container is published on `127.0.0.1:2909`; its address as seen by the container is the gateway of the Docker network (`docker network inspect deploy_default` shows it).

## A sample for nginx

```nginx
server {
    listen 443 ssl;
    server_name oa.example.com;
    # ssl_certificate and ssl_certificate_key ...

    client_max_body_size 1m;   # raise it to 15m if you upload files to the Workbench of a card

    location / {
        proxy_pass http://127.0.0.1:2909;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Connection "";
        proxy_buffering off;
        proxy_read_timeout 1h;
    }
}
```

Another proxy needs the same: the `Host` header unchanged, `X-Forwarded-Proto`, no buffering and a long read timeout for `/api/events`. Do not compress `text/event-stream`. The application gzips its static files, pages and JSON itself, so a proxy need not compress. HTTP/2 (which needs TLS in the browser) helps the first load, which fetches about 200 files.

## Typical mistakes

| What you see | Cause and cure |
|--------------|----------------|
| `Invalid host header` (status 400) for every page | The `Host` the browser used is not in `OPENARTIFACT_ALLOWED_HOSTS`. Add the name, or let the proxy pass the right one. |
| `Cross-origin request refused` when you save something; reading works | The proxy changed `Host`. Pass it on unchanged. |
| `Cross-site request refused` | The browser says the change was started by a page of another origin (another site, or another name or port of the same site). Use the application only at its own address. |
| `The request is too large` (status 413) | The body is above `OPENARTIFACT_MAX_REQUEST_BYTES`, or above the limit of the proxy. Raise the right one. |
| The board does not update by itself, or only after a delay | The proxy buffers `/api/events`, or its read timeout is shorter than 15 seconds. |
| You sign in and the next page asks again | `OPENARTIFACT_COOKIE_SECURE=true` and you reached the application by http: a browser does not keep a secure cookie that came over http. Use https. |
| `OPENARTIFACT_ALLOWED_HOSTS is empty: every Host header is accepted; name the host names the application is reached by` in the log | A warning, not an error. Set the list. |
| `Too many open event streams` (status 503) | More browser tabs than `OPENARTIFACT_MAX_SSE_SUBSCRIBERS` (50) keep the stream open. |

## Limits

- The application does not end TLS itself.
- The samples are samples. The application checks what it receives, not what your proxy is.

## Related pages

- [Operation and administration](operation.md)
- [Installing and starting](operation-install.md)
- [Getting in: tokens and checks](api-access.md)
