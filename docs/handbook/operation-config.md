---
id: operation-config
title: The settings of the environment
summary: Every environment variable of the application with its default and allowed values, grouped as server, logging, limits of the engine and access, and how the application reads them.
order: 2220
since: 0.1.0
tags: [configuration, environment, variables, env, settings, defaults, port, host, data directory, log level]
---

# The settings of the environment

Some settings are not in the application's pages but in its **environment**: they decide what the process is and what it may do, so they are for the person who runs the installation. This page lists the ones for the server, the data, the log, the limits of the engine and for access. The ones for Execute Command, the Code node, HTTP requests and coding agents are on [Settings for code, HTTP and coding agents](operation-config-code.md). What a user changes in the application itself is on [Instance settings and personal settings](operation-settings.md).

## How the application reads them

- Every setting is a variable with the prefix `OPENARTIFACT_`. The name is not case sensitive.
- The application reads the process environment and a file named `.env` in its working directory. In the compose file the file is `deploy/.env`, which the container gets whole. A variable in the environment wins over the file.
- A change takes effect **when the application starts**. Change the file, then restart; with Docker Compose run `docker compose -f deploy/docker-compose.yml up -d`, because a plain restart does not read `deploy/.env` again.
- A name with the prefix that is not a setting is **ignored**, and the application says so: after the start a window lists `Unknown setting OPENARTIFACT_API_TOCKEN`, with `Did you mean OPENARTIFACT_API_TOKEN?` when it is close to a real one. The names of the compose file and of the runner are known.
- A value of the wrong type or outside its range stops the start with a traceback that ends with `1 validation error for Settings` and the name of the setting.
- A value in a table below is not quoted; write `OPENARTIFACT_PORT=2909`. A list is separated by commas. A switch is `true` or `false`.

The column **Allowed** gives the range of a number, so `1 to 65535` includes both ends. The security settings are explained in [Credentials and security](security.md); here they are only listed.

## Server and data

| Variable | Default | Allowed | Meaning |
|----------|---------|---------|---------|
| `OPENARTIFACT_HOST` | `127.0.0.1` | text | The address the server listens on. The default is this machine only. The image sets `0.0.0.0`. Off loopback a token is required. |
| `OPENARTIFACT_PORT` | `2909` | 1 to 65535 | The port the server listens on. In Docker it is the port inside the container. |
| `OPENARTIFACT_DEBUG` | `false` | true or false | Debug mode: an unexpected error answers with its message and every SQL statement is logged. Never in production. |
| `OPENARTIFACT_DATA_DIR` | `/data` | a path | The folder of the database and the lock file. It is made if it does not exist. The image uses `/data`; by hand use a folder you can write. |
| `OPENARTIFACT_DATABASE_FILENAME` | `openartifact.db` | text | The name of the SQLite file inside the data directory. |

## Logging

| Variable | Default | Allowed | Meaning |
|----------|---------|---------|---------|
| `OPENARTIFACT_LOG_LEVEL` | `INFO` | one of DEBUG, INFO, WARNING, ERROR, CRITICAL | How much the log says. Not case sensitive; another word stops the start. `DEBUG` is for a short investigation. |

## Limits of the engine

| Variable | Default | Allowed | Meaning |
|----------|---------|---------|---------|
| `OPENARTIFACT_MAX_CONCURRENT_RUNS` | `8` | 1 to 1024 | Runs at the same time in the whole application. A further start is queued, not refused ([The queue and the limits of a run](executions-queue.md)). |
| `OPENARTIFACT_MAX_SSE_SUBSCRIBERS` | `50` | 1 to 100000 | Open live-update streams (browser tabs). A further one gets status 503. |
| `OPENARTIFACT_MAX_REQUEST_BYTES` | `8388608` | 1024 to 1.07374e+09 | The largest request body. A larger one gets status 413. A **Content length** the user raises in the settings must fit in it, and the form names this variable when it does not. |
| `OPENARTIFACT_RUN_INPUTS_MAX_BYTES` | `8388608` | 65536 to 2.68435e+08 | The most the inputs of one action or pipeline may be together. A call over it does not start. The settings check a raised **Content length** and **Size of a value kept whole** against it ([Sizes and limits of data](passing-data-limits.md)). |
| `OPENARTIFACT_EXECUTION_HISTORY_DEFAULT_KEEP` | `50` | 0 to 100000 | How many executions a card keeps when you set no number of your own; 0 keeps all ([What is kept and for how long](executions-retention.md)). |
| `OPENARTIFACT_CARD_SWEEP_INTERVAL_SECONDS` | `900` | 0 to 86400 | How often the card rules archive and delete cards, in seconds; 0 means only when the rules are saved ([Rules of a card](automation-card-rules.md)). |
| `OPENARTIFACT_GUARD_MIN_INTERVAL_SECONDS` | `30` | 0.1 to 86400 | The shortest interval a guard may check at, in seconds ([Guards](guards.md)). |
| `OPENARTIFACT_GUARD_MAX_FIRINGS` | `20` | 1 to 10000 | How often one guard may fire in one scope of one run. |
| `OPENARTIFACT_GUARD_TIMEOUT_SECONDS` | `600` | 0.1 to 86400 | How long a guard may take, in seconds. Then the flow goes on. |
| `OPENARTIFACT_HEARTBEAT_MIN_SPACING_SECONDS` | `1` | 0 to 3600 | The shortest time between two heartbeats of one execution, in seconds. A closer one gets status 429. |
| `OPENARTIFACT_LAYOUT` | empty | text | The path of a layout file (YAML or JSON) that puts parts of the user interface first and hides some. Read once at the start. `openartifact registry` shows what it did. |

## Access and security

| Variable | Default | Allowed | Meaning |
|----------|---------|---------|---------|
| `OPENARTIFACT_API_TOKEN` | empty | text | The access token. Set, the whole application asks for it. Empty, the pages are open and `/api/v1` and `/mcp` refuse everything ([Getting in](api-access.md)). |
| `OPENARTIFACT_SECRET_KEY` | `change-me-in-production` | text | Signs the session cookie and encrypts stored credentials. At least 32 characters when a token is set. Do not change it without the steps for a new key. |
| `OPENARTIFACT_SECRET_KEYS_PREVIOUS` | empty | text | Earlier secret keys, comma separated, newest first, so that stored credentials stay readable until `openartifact rekey` has written them again. |
| `OPENARTIFACT_ALLOWED_HOSTS` | empty | text | The host names the application answers to, comma separated, for example `oa.example.com, *.example.org`. Empty: with a token every host, without one only loopback names. |
| `OPENARTIFACT_ALLOW_OPEN_NETWORK` | `false` | true or false | Allows a start without a token on an address that is not loopback. Everybody who reaches the port can then use the application. |
| `OPENARTIFACT_COOKIE_SECURE` | `auto` | one of auto, true, false | Whether the session cookie is `Secure`. `auto` follows the request; `true` is right behind a proxy that ends TLS. |
| `OPENARTIFACT_SESSION_COOKIE_PERSISTENT` | `false` | true or false | `false`: a closed browser is signed out (the cookie has no lifetime). `true`: the cookie lasts as long as the session. |
| `OPENARTIFACT_SSO_LOGOUT_URL` | empty | text | Where a sign-out of an SSO session goes when the provider names no sign-out address of its own. Empty: the sign-out stays local and the sign-in page says so. |
| `OPENARTIFACT_PUBLIC_URL` | empty | text | The public address of the application (`https://oa.example.org`), when the sign-in cannot take it from the request. |
| `OPENARTIFACT_SESSION_MAX_DAYS` | `30` | 1 to 365 | The longest a browser session lasts, in days. |
| `OPENARTIFACT_SESSION_IDLE_MINUTES` | `10080` | 0 to 525600 | How long a session may stay unused, in minutes; 0 means no limit. |
| `OPENARTIFACT_SECURITY_EVENTS_KEEP_DAYS` | `365` | 1 to 3650 | How long a record of a security event is kept, in days. |
| `OPENARTIFACT_CREDENTIALS_ROTATION_GRACE_SECONDS` | `3600` | 0 to 2.592e+06 | How long the old token of a managed credential still works after a rotation, in seconds. |
| `OPENARTIFACT_OIDC_ISSUER` | empty | text | Single sign-on: the address of the OpenID Connect provider. The issuer, the client id and the client secret are all needed or none. |
| `OPENARTIFACT_OIDC_CLIENT_ID` | empty | text | Single sign-on: the name the provider knows this application by. |
| `OPENARTIFACT_OIDC_CLIENT_SECRET` | empty | text | Single sign-on: the client secret. |
| `OPENARTIFACT_OIDC_ALLOWED_EMAILS` | empty | text | Single sign-on: who may come in, by verified e-mail address, comma separated. At least one of the three lists is needed. |
| `OPENARTIFACT_OIDC_ALLOWED_USERS` | empty | text | Single sign-on: who may come in, by user name or subject. |
| `OPENARTIFACT_OIDC_ALLOWED_GROUPS` | empty | text | Single sign-on: who may come in, by group. |
| `OPENARTIFACT_OIDC_SCOPES` | `openid profile email groups` | text | What the sign-in asks the provider for. |
| `OPENARTIFACT_OIDC_BUTTON_LABEL` | `Sign in with SSO` | text | The text of the button on the sign-in page. |
| `OPENARTIFACT_OIDC_USERS_BY_SUBJECT_ONLY` | `false` | true or false | Match the allowed users against the subject only, not the user name. |
| `OPENARTIFACT_CSP_SCRIPT_UNSAFE_INLINE` | `false` | true or false | Opt-out: allows inline scripts in the Content-Security-Policy. Leave it off. |
| `OPENARTIFACT_DOCS_ENABLED` | `true` | true or false | Whether the interactive API page `/api/docs` is served. It loads its scripts from a public CDN. The OpenAPI document stays. |

## Relay for external agents

The relay lets an OpenCode or Claude Code agent reach a provider that is maintained in OpenArtifact; the key stays in the application ([External agents through your own gateway](agents-external-gateway.md)). It is off until the socket is set; the compose file of the deployment sets it.

| Variable | Default | Allowed | What it does |
|---|---|---|---|
| `OPENARTIFACT_RELAY_SOCKET` | empty | text | The Unix socket the relay serves on, an absolute path in an existing folder. Empty: no relay, and a run of an agent with a maintained provider is refused before its job starts. |
| `OPENARTIFACT_RELAY_MAX_REQUEST_BYTES` | `33554432` | 1.04858e+06 to 2.68435e+08 | The largest request body of one call of the agent. A larger one gets status 413. |
| `OPENARTIFACT_RELAY_IN_FLIGHT_PER_TOKEN` | `4` | 1 to 64 | Calls of one run at the same time. A further one gets status 429. |
| `OPENARTIFACT_RELAY_IN_FLIGHT_TOTAL` | `16` | 1 to 256 | Calls of all runs together at the same time. |
| `OPENARTIFACT_RELAY_REQUESTS_PER_MINUTE` | `120` | 1 to 100000 | Calls of one run in a minute. More get status 429. |
| `OPENARTIFACT_RELAY_REQUESTS_PER_RUN` | `5000` | 1 to 1e+07 | Calls of one run in all. Then status 403 for the rest of the run. |
| `OPENARTIFACT_RELAY_RESPONSE_BYTES_PER_RUN` | `268435456` | 1.04858e+06 to 6.87195e+10 | Bytes of answers one run may receive. An answer beyond it is cut off. |
| `OPENARTIFACT_RELAY_IDLE_SECONDS` | `120` | 1 to 3600 | How long an answer of the provider may stay silent, in seconds, before the relay ends it. |
| `OPENARTIFACT_RELAY_CONNECT_SECONDS` | `10` | 1 to 120 | How long the relay waits to reach the provider, in seconds. |
| `OPENARTIFACT_RELAY_MAX_REFUSALS` | `20` | 1 to 1000 | Refused calls of one run (wrong path, model or size) before its token is revoked. |
| `OPENARTIFACT_RELAY_UNKNOWN_TOKENS_PER_MINUTE` | `120` | 1 to 100000 | Calls with an unknown token the relay still answers in a minute, for all together. More get status 429. |
| `OPENARTIFACT_RELAY_DEADLINE_GRACE_SECONDS` | `120` | 0 to 3600 | How long a run's token lives beyond the time limit of its job, in seconds. |

## Typical mistakes

| What you see | Cause and cure |
|--------------|----------------|
| `Unknown setting OPENARTIFACT_...` in the window of the application | A misspelt name. It is ignored, so the default is in force. Correct the name and restart. |
| A change in `deploy/.env` has no effect | The container was only restarted. Run `docker compose -f deploy/docker-compose.yml up -d` so that it is made again with the new file. |
| A setting is in the file and not in effect | A variable of the same name in the environment of the process wins over the file. |
| `OPENARTIFACT_ALLOWED_HOSTS is empty: every Host header is accepted; name the host names the application is reached by` in the log | The warning with a token and no list of hosts ([Behind a reverse proxy](operation-proxy.md)). |

## Limits

- The settings of this page are read once. There is no way to change them while the application runs.
- Only the settings listed here exist. Two more are used by the tests of the product and are never set in an installation.

## Related pages

- [Operation and administration](operation.md)
- [Settings for code, HTTP and coding agents](operation-config-code.md)
- [Instance settings and personal settings](operation-settings.md)
- [Installing and starting](operation-install.md)
