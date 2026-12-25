# Configuration reference

Every setting is an environment variable with the prefix `OPENARTIFACT_`. The application reads them
from the process environment and, outside Docker, from a `.env` file in its working directory
(`.env` at the repository root for a local run). The single source of names, defaults and bounds is
[`config.py`](../../openartifact/config.py); a variable it does not know is ignored. A
value outside its bounds, or one of the wrong type, stops the start with an error that names the variable.

With Docker Compose the variables go into `deploy/.env` (copy of [`deploy/.env.example`](../../deploy/.env.example));
the compose file passes the whole file to the container and also reads it for its own substitutions.

Read first: [Security](security.md) (what the token protects, what Execute Command nodes can do),
[Credentials](credentials.md) (what the secret key encrypts) and [Execution nodes](execution-nodes.md)
(Code and HTTP nodes). The vulnerability policy is in [SECURITY.md](../../SECURITY.md).

## Server

| Variable | Type | Default | Bounds | Meaning |
|----------|------|---------|--------|---------|
| `OPENARTIFACT_HOST` | string | `127.0.0.1` | none | Address the server binds to inside its process or container. The default keeps a start by hand reachable from this machine only; `0.0.0.0` listens on every interface, so set it deliberately and set a token first, because without one the pages and the browser API are open to everyone who can reach the port: the application refuses to start on an address other than loopback without a token, unless `OPENARTIFACT_ALLOW_OPEN_NETWORK=true`. The Docker image sets `0.0.0.0` itself (inside the container the application must listen on every address); there the published address is `OPENARTIFACT_BIND`. |
| `OPENARTIFACT_PORT` | integer | `2909` | valid TCP port | Port the server listens on. In Docker it is the port *inside* the container; the published port is `OPENARTIFACT_PUBLISHED_PORT`. |
| `OPENARTIFACT_ALLOW_OPEN_NETWORK` | boolean | `false` | | Lets the application start without `OPENARTIFACT_API_TOKEN` although `OPENARTIFACT_HOST` is not loopback (`0.0.0.0`, `::`, an address of the network): everyone who can reach the port can then use it, and the start logs a warning. Off: that start is refused with a message that names the token and this switch. A start on loopback (`127.0.0.1`, `::1`, `localhost`) without a token needs no switch and only warns. |
| `OPENARTIFACT_DEBUG` | boolean | `false` | | Debug mode: SQL echo, and an unexpected error answers with its message instead of `Internal server error`. Never in production. |

## Database

| Variable | Type | Default | Bounds | Meaning |
|----------|------|---------|--------|---------|
| `OPENARTIFACT_DATA_DIR` | path | `/data` | | Directory of the database file; created if it does not exist. Outside Docker `/data` is usually not writable: use `./.data`. |
| `OPENARTIFACT_DATABASE_FILENAME` | string | `openartifact.db` | | Name of the SQLite file inside the data directory. |

The database is SQLite in WAL mode and stays so ([ADR-020](../architecture/adr/020-sqlite-stays-postgres-as-data-source.md)).

## Security

| Variable | Type | Default | Bounds | Meaning |
|----------|------|---------|--------|---------|
| `OPENARTIFACT_SECRET_KEY` | string | `change-me-in-production` | at least 32 characters when a token is set or credentials are stored | Binds the browser sessions **and is the source of the key that encrypts stored credentials** (AES-256-GCM, key derived with HKDF). Required as soon as a token is set: an empty or default key stops the start. To change it, keep the old one in `OPENARTIFACT_SECRET_KEYS_PREVIOUS` and run `openartifact rekey` ([rotation](operations.md#token-rotation-and-key-rotation)); a new key signs every browser out. Generate: `openssl rand -hex 32`. See [Credentials](credentials.md). |
| `OPENARTIFACT_SECRET_KEYS_PREVIOUS` | string | *(empty)* | comma separated, newest first | Keys before the current one: stored credentials written with them stay readable until `openartifact rekey` has written them again (SA-07). Remove them afterwards. |
| `OPENARTIFACT_API_TOKEN` | string | *(empty)* | at least 32 characters when set | The one access token (`openssl rand -hex 32`); a shorter one stops the start. Set: the whole application asks for it (sign-in page, `Authorization: Bearer`). Empty: pages and browser API are open, `/api/v1` and `/mcp` answer `401`, Execute Command nodes are refused (see `OPENARTIFACT_CODE_NODES_WITHOUT_TOKEN`), credentials cannot be stored, and the log warns at startup. See [Sign in and use the API](integration.md). |
| `OPENARTIFACT_ALLOWED_HOSTS` | string | *(empty)* | comma-separated; `*.example.org` allowed | Host names the application answers to, for example `oa.example.com, *.example.org`. Any other `Host` header gets `400`. Empty: with a token every host is accepted (the start warns); **without a token only `localhost`, `127.0.0.1` and `[::1]`** (any port), so that a page that rebinds its own name to this machine is refused (SA-04). `/health` is always reachable, so container health checks work. |
| `OPENARTIFACT_SESSION_COOKIE_PERSISTENT` | boolean | `false` | `true` / `false` | `false`: the session cookie ends when the browser closes (no `Max-Age`, no `Expires`), so a new window after closing the browser asks for the sign-in again. `true`: the cookie lasts `OPENARTIFACT_SESSION_MAX_DAYS` days. The server-side limits (`SESSION_MAX_DAYS`, `SESSION_IDLE_MINUTES`) apply in both modes. Browser session restore ("continue where you left off") can bring a session cookie back; a low idle limit bounds that. A password manager may still hold the API token: do not save it on a shared computer. |
| `OPENARTIFACT_SSO_LOGOUT_URL` | URL | empty | absolute `http(s)` address | Where a logout of an SSO session sends the browser when the provider's discovery document has no `end_session_endpoint`. Normally the logout uses the discovery document's address with `id_token_hint` (the ID token stays on the server) and `post_logout_redirect_uri` set to this application's `/login`, which must be registered at the provider (Authelia: the client's `post_logout_redirect_uris`). With neither, the logout is local and the sign-in page says the provider session may still be active. |
| `OPENARTIFACT_SESSION_MAX_DAYS`, `OPENARTIFACT_SESSION_IDLE_MINUTES` | integer | `30`, `10080` | 1 to 365; 0 to 525600 | The longest a browser session lasts and how long it may stay unused (0: no idle limit). Sessions are kept on the server: a sign-out ends every copy of the cookie, the operator ends any one at `/api/sessions` (WP-05). |
| `OPENARTIFACT_OIDC_USERS_BY_SUBJECT_ONLY` | boolean | `false` | | Match `OPENARTIFACT_OIDC_ALLOWED_USERS` against the subject (`sub`) only, for providers where people can change their own user name (SA-17). |
| `OPENARTIFACT_SECURITY_EVENTS_KEEP_DAYS` | integer | `365` | 1 to 3650 | How long a security event is kept ([incident response](operations.md#security-events-and-incident-response)). |
| `OPENARTIFACT_OIDC_ISSUER`, `OPENARTIFACT_OIDC_CLIENT_ID`, `OPENARTIFACT_OIDC_CLIENT_SECRET` | text | empty | all three or none | Single sign-on through OpenID Connect next to the API token (ADR-043): the provider's address (its `/.well-known/openid-configuration` is read), the client it knows this application as, and the client secret. Needs `OPENARTIFACT_API_TOKEN` and a list of who may come in. See [Reverse proxy](reverse-proxy.md) for an Authelia example. |
| `OPENARTIFACT_OIDC_ALLOWED_EMAILS`, `OPENARTIFACT_OIDC_ALLOWED_USERS`, `OPENARTIFACT_OIDC_ALLOWED_GROUPS` | comma separated | empty | at least one when SSO is on | Who may sign in with SSO: verified e-mail addresses, user names (`preferred_username` or `sub`), groups. One match is enough. |
| `OPENARTIFACT_OIDC_SCOPES` | text | `openid profile email groups` | | What the sign-in asks the provider for. |
| `OPENARTIFACT_OIDC_BUTTON_LABEL` | text | `Sign in with SSO` | | The text of the button on the sign-in page. |
| `OPENARTIFACT_PUBLIC_URL` | URL | empty | | The public address of this application when the redirect address cannot be taken from the request (`https://oa.example.org`); the provider must list `<it>/login/sso/callback` as a redirect URI. |
| `OPENARTIFACT_COOKIE_SECURE` | `auto` / `true` / `false` | `auto` | the three values | `auto`: the session cookie is `Secure` (and named `__Host-oa_session`) when the request scheme is `https`. `true`: always (and HSTS is sent even if the proxy does not forward the scheme); right behind a TLS-terminating proxy. `false`: never. The application sends `Strict-Transport-Security` whenever the request is https. See [Reverse proxy](reverse-proxy.md). |
| `OPENARTIFACT_MAX_REQUEST_BYTES` | integer | `8388608` | at least 1 | Largest request body in bytes (8 MiB: ten texts of 100,000 characters, the default content length, of the widest UTF-8, 4 bytes each, are 4 MB, and the JSON around them; a raised `content_max_chars` is checked against it); a larger one gets `413`. The sign-in form has its own cap of 4096 bytes. |
| `OPENARTIFACT_RUN_INPUTS_MAX_BYTES` | integer | `8388608` | 64 KiB to 256 MiB | The most the inputs of one action or pipeline may be together (JSON in UTF-8); a call over it does not start and the message says the size. 8 MiB hold twenty texts of 100,000 characters of 4 bytes each. The inputs stay in memory as long as the run does, so a larger value costs memory for every run that holds such inputs. |
| `OPENARTIFACT_DOCS_ENABLED` | boolean | `true` | | Whether the interactive API page `/api/docs` (Swagger UI) is served. It loads its scripts and styles from `cdn.jsdelivr.net`, the only asset the application takes from outside, so a browser without access to the CDN, or an operator who allows no external origin, sees an empty page. `false` removes the page (404) and its own Content-Security-Policy; the OpenAPI document at `/openapi.json` stays (behind the token). |
| `OPENARTIFACT_CSP_SCRIPT_UNSAFE_INLINE` | boolean | `false` | | Opt-out only: adds `'unsafe-inline'` to the `script-src` of the Content-Security-Policy. The pages have no inline scripts, so the default policy is `script-src 'self'`. Leave it off. |

## Run limits

| Variable | Type | Default | Bounds | Meaning |
|----------|------|---------|--------|---------|
| `OPENARTIFACT_MAX_CONCURRENT_RUNS` | integer | `8` | at least 1 | Pipeline runs that may be active at the same time; a further start is queued and begins when one ends (`202`, [ADR-129](../architecture/adr/129-execution-queue.md)). Dry runs are never held back. A run that waits for the weighted quota holds no place of it; the quota applies in addition and the strictest limit wins ([ADR-128](../architecture/adr/128-weighted-quota-of-executions.md)). |
| `OPENARTIFACT_MAX_SSE_SUBSCRIBERS` | integer | `50` | at least 1 | Open live-update streams (browser tabs); a further one gets `503`. |
| `OPENARTIFACT_GUARD_MIN_INTERVAL_SECONDS` | number | `30` | 0.1 to 86400 | The shortest interval an interval guard may check at; a guard asking for less is refused (`422`) ([Guards](guards.md)). |
| `OPENARTIFACT_GUARD_MAX_FIRINGS` | integer | `20` | 1 to 10000 | Firings of one guard on one scope in one run; the next one is skipped and the cap is recorded once. |
| `OPENARTIFACT_GUARD_TIMEOUT_SECONDS` | number | `600` | 0.1 to 86400 | How long a guard (its condition and its own action) may take; then it is recorded as failed and the flow goes on. |
| `OPENARTIFACT_HEARTBEAT_MIN_SPACING_SECONDS` | number | `1` | 0 to 3600 | The shortest spacing of two heartbeats of one execution; a closer one gets `429`. |
| `OPENARTIFACT_CARD_SWEEP_INTERVAL_SECONDS` | number | `900` | 0 to 86400 | How often the card rules archive and delete cards (also whenever rules are saved); `0`: only then. |

The limits of a single execution (how many steps, how much time, how many items a list may have, how many rounds a Repeat may run and how many files, how large, a Workbench may keep) and the three sizes (the content length, the size of a value kept whole and the default size of a Build Context package, [ADR-178](../architecture/adr/178-the-sizes-a-user-sets-are-read-from-one-place.md)) are not environment variables: they are set on
*Settings > Personal > Execution* in the web interface (the old address `/settings/run-limits` redirects there) or with `PUT /api/v1/settings/run-limits`, take effect for the executions
that start afterwards and are kept in the database ([ADR-039](../architecture/adr/039-edit-fields-switch-rules-and-run-limits.md)).

A loop ([For Each](execution-nodes.md#for-each), [ADR-121](../architecture/adr/121-for-each-as-a-branch-with-a-back-edge.md)) is held in by three of these limits and one of its own: `list_max_items` (the items), `max_steps` (every visit of a node in the branch is a step: a loop of 100 items with 5 nodes takes about 600 of the 1000 steps, so raise
`max_steps` for long loops or lower the list), `time_limit_minutes`, and the setting *Longest time* of the node itself (`max_minutes`, 60 by default, 1 to 1440, checked between two items). A [Repeat](execution-nodes.md#repeat) ([ADR-122](../architecture/adr/122-repeat-rounds-the-progress-rule-and-the-limit.md)) has its own *Most rounds* (5 by default, 1 to 100) and the operator's `loop_max_rounds` below caps it; it is checked between two rounds like the time. The sizes of what a loop collects are settings of the node (`size_limit`, `item_limit`), by default and at most `value_max_kib` below.

| Setting (`PUT /api/settings/run-limits`) | Default | Bounds | Meaning |
|---|---|---|---|
| `max_steps` | 1000 | 10 to 100000 | Steps one execution may take |
| `content_max_chars` | 100000 | 100000 to 250000 | The content length: the longest content text (a card body, a comment, a prompt, a text setting of a node, a text input or output, a field of an answer format, a list entry). A write reads the value stored now, an execution the value it started with; it can only be raised, and lowering it again leaves longer stored texts whole and readable ([ADR-178](../architecture/adr/178-the-sizes-a-user-sets-are-read-from-one-place.md), addendum 3) |
| `value_max_kib` | 960 | 960 to 2048 | The size of a value kept whole: a list, a joined or collected text, a Build Context package, the rows of a query, the `data` of a Code node, the stored output of a step ([ADR-178](../architecture/adr/178-the-sizes-a-user-sets-are-read-from-one-place.md), addenda 1 and 2) |
| `context_default_kib` | 960 | 1 to `value_max_kib` | The *Size limit* of a Build Context node that sets none of its own |
| `time_limit_minutes` | 0 (none) | 0 to 10080 | How long one execution may run |
| `loop_max_rounds` | 100 | 1 to 1000 | The most rounds a [Repeat](execution-nodes.md#repeat) runs, whatever its own setting *Most rounds* says: the lower of the two counts, and a Repeat that reaches it leaves by *Limit reached* ([ADR-122](../architecture/adr/122-repeat-rounds-the-progress-rule-and-the-limit.md)). Changed on *Settings > Personal > Execution* (*Rounds per Repeat*, saved with the other limits) or through the API. An execution keeps the value it started with; a snapshot of before has the default. |
| `workbench_max_files` | 50 | 1 to 1000 | The most files one execution may keep in the Workbench of its card ([Workbench node](execution-nodes.md#workbench-node), [ADR-123](../architecture/adr/123-the-workbench-of-a-card.md)); one more fails the node with `limit_reached`. Changed on *Settings > Personal > Execution* (*Workbench files*) or through the API |
| `workbench_max_file_kib` | 1024 | 1 to 10240 | The most KiB of text one Workbench file may hold (*Workbench file size*) |
| `workbench_max_total_kib` | 5120 | 1 to 102400 | The most KiB of all Workbench files one execution may keep together (*Workbench total size*). Values above the defaults are the user's responsibility |
| `list_max_items` | 200 | 1 to 1000 | The most items of a list that Split List and Join List take in; more fails the node with the error kind `limit_reached` ([ADR-120](../architecture/adr/120-lists-are-arrays-in-data.md)). Changed on *Settings > Personal > Execution* (*Items per list*, saved with the other limits) or through the API. An execution keeps the value it started with; a snapshot of before has the default. |

The Workbench of an archived card is deleted by the cleaning pass this many days after the card was archived: the personal setting `storage_workbench_days` (*Settings > Personal > Data storage*, *Workbench after archive*, 1 to 36500 days, off by default, switched on to 14; the preview of a pass lists it as *Workbench files of archived cards older than the set days*; see [database size](operations.md#database-size-and-history-retention)). The files of a running execution are never in it.

## Execution history

| Variable | Type | Default | Bounds | Meaning |
|----------|------|---------|--------|---------|
| `OPENARTIFACT_EXECUTION_HISTORY_DEFAULT_KEEP` | integer | `50` | 0 to 100000 | The operator's guard: how many executions of an artifact are kept at most (there is no per-artifact policy; the retention rules add to this); the oldest finished ones beyond that are deleted (a running one and the newest one are never deleted by retention). `0` keeps all of them: the database then grows with every run (step outputs of up to 1 MiB each), so use it only with a policy per artifact. The user can replace this number in *Settings → Personal → Data storage* (empty keeps this value). See [Execution history](execution-history.md) and [Database size](operations.md#database-size-and-history-retention). |

## Code and HTTP nodes

| Variable | Type | Default | Bounds | Meaning |
|----------|------|---------|--------|---------|
| `OPENARTIFACT_CODE_NODES_ENABLED` | boolean | `false` | | Whether Execute Command nodes and the Execute Command Tool of agents run. **Off unless you switch them on**: without `true` a node fails with a message that names this variable, the editor says it is switched off, and existing nodes stay editable. Where they run is `OPENARTIFACT_CODE_RUNTIME`. **Installations that used Code nodes before ADR-075 must set it to `true`** (see [updating](operations.md#update)). |
| `OPENARTIFACT_CODE_NODES_WITHOUT_TOKEN` | boolean | `false` | | Execute Command nodes need `OPENARTIFACT_API_TOKEN`. In open mode (no token) they are refused unless this is `true`. It exists for local development on `127.0.0.1`; never set it on a reachable instance. |
| `OPENARTIFACT_CODE_SCRIPTS_ENABLED` | boolean | `true` | | Whether Code nodes (kind `script`: Python without commands, [ADR-118](../architecture/adr/118-code-node-python-without-commands.md)) run. **On by default**, unlike Execute Command: a Code node has no network, no secrets, no workspace and no commands, so it needs no consent; `false` forbids it (the node then fails with a message that names this variable and the editor marks it *Switched off*). It **needs the runner**: with `OPENARTIFACT_CODE_RUNTIME=unsandboxed` or an unreachable runner it fails and never runs in the application. Independent of `OPENARTIFACT_CODE_NODES_ENABLED`. It shares the limits `OPENARTIFACT_CODE_MEMORY_LIMIT_MB`, `..._CPU_LIMIT`, `..._FILE_SIZE_LIMIT_MB`, `..._OPEN_FILES_LIMIT`, `..._OUTPUT_LIMIT_BYTES`; its processes are at most 16 whatever `..._PROCESS_LIMIT` says. Like Execute Command it needs `OPENARTIFACT_API_TOKEN`. |
| `OPENARTIFACT_CODE_RUNTIME` | `sandbox` / `unsandboxed` | `sandbox` | | `sandbox`: every job runs in a container of its own, started by the runner service ([ADR-113](../architecture/adr/113-execution-runtime-with-a-container-per-job.md)); without a reachable runner the node fails, it never falls back. `unsandboxed`: as a child of the application with its rights over the database, the network and its processes: development and tests only (the start warns). |
| `OPENARTIFACT_CODE_RUNNER_SOCKET` | path | `/run/openartifact-runner/runner.sock` | | The runner's socket (the volume `runner-socket` in compose). |
| `OPENARTIFACT_CODE_NETWORK_ALLOWED` | boolean | `false` | | Whether an Execute Command node may ask for network access at all; the runner must offer a network too (`OPENARTIFACT_RUNNER_NETWORK`). Off: no job has a network interface. |
| `OPENARTIFACT_CODE_CPU_LIMIT` | number | `1.0` | more than 0, at most 64 | CPUs one job may use (a cgroup limit of its container). |
| `OPENARTIFACT_RUN_FILES_MAX_COUNT` | integer | `50` | 1 to 200 | Files one Code node may return in `result["files"]` ([ADR-119](../architecture/adr/119-files-of-an-execution-and-input-files-for-the-code-node.md)). More fails the node with `result_invalid`. |
| `OPENARTIFACT_RUN_FILES_MAX_FILE_BYTES` | integer | `1048576` | 1024 to 4 MiB | Bytes of the text of one file a Code node returns. |
| `OPENARTIFACT_RUN_FILES_MAX_NODE_BYTES` | integer | `5242880` | 1024 to 16 MiB | Bytes of all files of one node (the result of a script is carried on a channel of 16 MiB). |
| `OPENARTIFACT_RUN_FILES_MAX_EXECUTION_BYTES` | integer | `52428800` | 1024 to 1 GiB | Bytes of all files the nodes of **one execution** keep in the database (`run_files`, compressed on disk, removed when the execution ends). A node whose files would pass it fails with `result_invalid` and the sizes in the reason; nothing of it is stored. Not a limit of all executions together. |
| `OPENARTIFACT_SCRIPT_INPUT_MAX_BYTES` | integer | `2097152` | 1024 to 2 MiB | Bytes of the input files one Code node may open under `in/`. It cannot be raised above 2 MiB: the request to the runner is bounded to 4 MiB. |
| `OPENARTIFACT_CODE_OUTPUT_LIMIT_BYTES` | integer | `65536` | at least 1 | Largest stdout and stderr (each, in bytes) kept of an Execute Command node; the rest is cut off. A node may set a lower *Output limit* of its own; this one is the ceiling. |
| `OPENARTIFACT_CODE_MEMORY_LIMIT_MB` | integer | `512` | 64 to 65536 | Address space (virtual memory) of an Execute Command node's process in MiB (`RLIMIT_AS`). Python and the shell need little; runtimes that reserve much address space (Java, Node.js, Go) need more. |
| `OPENARTIFACT_CODE_PROCESS_LIMIT` | integer | `64` | 1 to 4096 | Processes and threads an Execute Command node may add (`RLIMIT_NPROC`). The kernel counts per user, not per process tree, so the limit is the user's current count plus this number. Does not apply to a process that runs as root. |
| `OPENARTIFACT_CODE_FILE_SIZE_LIMIT_MB` | integer | `64` | 1 to 10240 | Largest file in MiB an Execute Command node's process may write (`RLIMIT_FSIZE`). |
| `OPENARTIFACT_CODE_OPEN_FILES_LIMIT` | integer | `256` | 16 to 65536 | Open files of an Execute Command node's process (`RLIMIT_NOFILE`). |
| `OPENARTIFACT_HTTP_RESPONSE_LIMIT_BYTES` | integer | `1048576` | at least 1 | Largest response body (bytes) an HTTP node reads; the rest is cut off. |
| `OPENARTIFACT_HTTP_ALLOW_PRIVATE_NETWORKS` | boolean | `false` | | Whether HTTP nodes, GitHub nodes and Postgres nodes may call loopback, private, link-local and carrier-grade NAT addresses (a Postgres node also needs its own *Private network* switch). Off by default (protects the host network); self-hosters calling their own services switch it on. Metadata, unspecified and multicast addresses stay blocked. An Execute Command node is not bound by this: it reaches whatever the application reaches. |
| `OPENARTIFACT_LLM_ALLOW_PRIVATE_NETWORKS` | boolean | `false` | | Whether an MCP Client or a Postgres Tool of an agent may be on a loopback, private or link-local address (a service on this host or in the internal network). It is the operator's half of the permission: the tool must also have its own *Private network* switch on. An LLM provider needs no setting (ADR-042). Independent of `OPENARTIFACT_HTTP_ALLOW_PRIVATE_NETWORKS`: it does not open HTTP nodes. Metadata, unspecified and multicast addresses stay blocked. See [Agents and LLM providers](agents.md). |

In the sandbox the `CODE_*` limits are the limits of one job's container (memory, processes, CPUs as cgroup limits, file size
and open files as ulimits); the runner lowers each to its own ceiling (`OPENARTIFACT_RUNNER_*_MAX*`). The runner's own settings
(`OPENARTIFACT_RUNNER_IMAGE`, `…_SCOPE`, `…_MAX_PARALLEL`, `…_NETWORK`, `…_WORKSPACES`, `…_DOCKER_SOCKET`) are read by the
runner service only: see [deploy/README.md](../../deploy/README.md#the-runner-execute-command-adr-113) and
[Operate the Docker deployment](operations.md#execute-command-nodes-in-the-container).

## External coding agents

A coding-agent CLI (Claude Code, OpenCode) runs in a job of the runner, never on the host ([ADR-116](../architecture/adr/116-external-coding-agents-through-the-runner.md),
[deploy/README.md](../../deploy/README.md#external-coding-agents-adr-116)). The CLI is installed, updated and rolled back in **Settings, Personal, Runtimes** (operator only) or with `openartifact external status | install | ping`; an agent chooses its runtime in the agent editor (see [Agents](agents.md#the-runtime-of-an-agent-adr-116-addendum-2)).

| Variable | Type | Default | Bounds | Meaning |
|----------|------|---------|--------|---------|
| `OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED` | boolean | `false` | | Whether an external agent's job and the install job may ask for network access (the model server, the CLI's download). A switch of its own: `OPENARTIFACT_CODE_NETWORK_ALLOWED` does not open it. The runner must offer the agent network too (compose does). The network is not filtered unless you switch on the egress proxy (compose profile `egress`, below): a job with it holds the model key and can reach the internet, so use external agents only on repositories you trust (read the warning in the deploy README). |
| `OPENARTIFACT_EXTERNAL_AGENTS_PROTECTED_BRANCHES` | text | *(empty)* | comma-separated branch names | Names of branches that no node moves or deletes, whatever a pipeline says (`release, staging`). The default branch of a repository is always protected and need not be listed. The *Branch* writes of the GitHub node read it ([ADR-104](../architecture/adr/104-github-node-writes-behind-a-switch-per-group.md), update of 2026-12-13). |
| `OPENARTIFACT_EXTERNAL_CLAUDE_CODE_VERSION` | text | `2.1.326` | `N.N.N` | The fixed version of Claude Code that `openartifact external install claude-code` installs. Never a channel. |
| `OPENARTIFACT_EXTERNAL_OPENCODE_VERSION` | text | `1.19.6` | `N.N.N`, one the installer pinned | The fixed version of OpenCode that `openartifact external install opencode` installs. Only a version whose archive's SHA256 is pinned in `openartifact/runtime/installer.py` is accepted. |

The memory of an agent job is at least **2048 MiB** whatever `OPENARTIFACT_CODE_MEMORY_LIMIT_MB` says (the CLI needs it: measured up to 1.4 GiB,
[ADR-138](../architecture/adr/138-an-agent-job-gets-2048-mib-of-memory.md)); a higher value of that setting wins, up to the runner's ceiling
`OPENARTIFACT_RUNNER_MEMORY_MAX_MB` (default 2048, which compose passes on). What a job writes to its `/job` and `/tmp` counts against it.
A run the sandbox stopped for its memory ends with the reason "The job ran out of memory and was stopped" and names both settings.

The runner's own settings for agents (`OPENARTIFACT_RUNNER_AGENT_IMAGE`, `…_TOOLS_VOLUME`, `…_AGENT_NETWORK`, `…_AGENT_TIMEOUT_MAX_SECONDS`)
are set by the compose file; the compose variables `OPENARTIFACT_AGENT_IMAGE`, `OPENARTIFACT_AGENT_TOOLS_VOLUME` and `OPENARTIFACT_AGENT_NETWORK` rename the parts.
`OPENARTIFACT_RUNNER_RELAY_VOLUME` (compose: `OPENARTIFACT_RELAY_VOLUME`, default `openartifact-relay-socket`) names the volume with the socket of the application's relay ([ADR-184](../architecture/adr/184-a-provider-maintained-in-the-application-serves-external-agents-through-a-relay.md)): the runner mounts it **read-only** at `/relay` in an agent job whose request asks for the relay, and in no other job; a runner without it refuses such a request with the setting's name.
`OPENARTIFACT_RUNNER_AGENT_PROXY` (compose: `OPENARTIFACT_AGENT_PROXY`, default empty) is the address (`http://host:port`, no credentials) of the egress proxy: the runner gives it as `HTTP_PROXY`, `HTTPS_PROXY` and `NO_PROXY` (lower case too) to agent and install jobs that join the agent network, and with it set it refuses
such jobs when that network is not internal. It belongs to the compose profile `egress` (`COMPOSE_PROFILES=egress`, `OPENARTIFACT_AGENT_NETWORK=openartifact-agents-egress`, the list `OPENARTIFACT_EGRESS_ALLOW_FILE`): [deploy/README.md](../../deploy/README.md#the-egress-proxy-optional), [Security, 5e](security.md#5e-the-egress-proxy-agent-jobs-reach-a-list-of-hosts-and-nothing-else-optional).

## Relay of model calls

The relay lets the job of an external coding agent reach its model through the application, with the provider's key staying in the application ([ADR-184](../architecture/adr/184-a-provider-maintained-in-the-application-serves-external-agents-through-a-relay.md), proposed). It is a second, small listener on a Unix socket inside the application's own process. It is **off unless `OPENARTIFACT_RELAY_SOCKET` is set**; the compose file of the deployment sets it to `/run/openartifact-relay/relay.sock` (the volume `relay-socket`, [deploy/README.md](../../deploy/README.md)), so it is on there. An OpenCode or Claude Code agent with a provider that is maintained in the application ([External agents through your own gateway](../handbook/agents-external-gateway.md)) uses it, and **a run of such an agent is refused before its job starts when the relay is off** (`The relay is not available: ...`); an agent with an own connection, or a free model of OpenCode, does not use it. The step of a run that went through the relay shows what it used (`detail.relay`: requests, refused, bytes in and out; [the handbook](../handbook/agents-external-gateway.md#what-the-relay-is-and-what-a-step-shows)). A run holds a token for one provider, one interface and one model, and the relay forwards `POST /v1/chat/completions`, `POST /v1/messages` and `POST /v1/messages/count_tokens` to that provider and answers `GET /v1/models` itself; every other path is a 404. The limits below hold a run to what a coding loop needs; the numbers are estimates to be measured. The access gate of the application does not apply to the socket (it has no API): only a valid token passes.

| Variable | Type | Default | Bounds | Meaning |
|----------|------|---------|--------|---------|
| `OPENARTIFACT_RELAY_SOCKET` | path | *(empty: off)* | an absolute path in an existing directory | The Unix socket the relay serves on. The file is made when the application starts (a stale one of an earlier start is replaced; a file that is no socket, or a socket another process serves, is not touched and the relay stays off with an error in the log), may be used by any user (mode 0666: the user of a job is random) and is removed when the application stops. The application starts without the relay when the socket cannot be made. |
| `OPENARTIFACT_RELAY_MAX_REQUEST_BYTES` | integer | `33554432` (32 MiB) | 1 MiB to 256 MiB | Largest request body (`413` above), the size of the runner's request ([ADR-178](../architecture/adr/178-the-sizes-a-user-sets-are-read-from-one-place.md)). A request with a `Content-Encoding` is refused (`415`). |
| `OPENARTIFACT_RELAY_IN_FLIGHT_PER_TOKEN` | integer | `4` | 1 to 64 | Requests of one run in flight; another gets `429` with `retry-after: 1`. |
| `OPENARTIFACT_RELAY_IN_FLIGHT_TOTAL` | integer | `16` | 1 to 256 | Requests in flight for all runs together. |
| `OPENARTIFACT_RELAY_REQUESTS_PER_MINUTE` | integer | `120` | 1 to 100000 | Requests of one run in a minute; more gets `429` with the whole seconds to wait in `retry-after`. |
| `OPENARTIFACT_RELAY_REQUESTS_PER_RUN` | integer | `5000` | 1 to 10000000 | Requests of one run in all; then `403` for the rest of the run. |
| `OPENARTIFACT_RELAY_RESPONSE_BYTES_PER_RUN` | integer | `268435456` (256 MiB) | 1 MiB to 64 GiB | Bytes of answers one run may receive; a stream that goes beyond is ended, the CLI sees a dropped connection. |
| `OPENARTIFACT_RELAY_IDLE_SECONDS` | integer | `120` | 1 to 3600 | The longest silence of the provider between two chunks (a stream's pings count), and before its first; also how long the CLI may take between two pieces of its body (`408`). A provider that stays silent is a `504`. |
| `OPENARTIFACT_RELAY_CONNECT_SECONDS` | integer | `10` | 1 to 120 | How long the relay waits to resolve the provider's host and connect to it (`504`; a refused connection is a `502`). |
| `OPENARTIFACT_RELAY_MAX_REFUSALS` | integer | `20` | 1 to 1000 | A token that is refused this many times (an unknown path, a wrong interface or model, a body that is too large) is revoked: a loop of refusals is not a CLI. A rate limit does not count. |
| `OPENARTIFACT_RELAY_UNKNOWN_TOKENS_PER_MINUTE` | integer | `120` | 1 to 100000 | Requests with a token the relay does not know that it still answers (`401`) in a minute, for the relay as a whole; more are turned away with `429`. Runs with a valid token are not held up by it. |
| `OPENARTIFACT_RELAY_DEADLINE_GRACE_SECONDS` | integer | `120` | 0 to 3600 | Seconds a run's token lives beyond the job's time limit (read where the token is opened). |

Two settings belong together, and the compose file sets both: the application makes the socket in a directory (`OPENARTIFACT_RELAY_SOCKET`), and that directory is the named volume that the runner shows to the agent jobs that ask for the relay (`OPENARTIFACT_RUNNER_RELAY_VOLUME`, on the runner, not in the application). The runner's setting is the operator's alone: a job asks for the relay with a flag, never with a path.

| Variable (of the runner) | Type | Default | Bounds | Meaning |
|----------|------|---------|--------|---------|
| `OPENARTIFACT_RUNNER_RELAY_VOLUME` | name | *(empty: no job gets the relay)* | a Docker volume name, letters, digits, `_`, `.`, `-`, at most 63 characters, not a path | The named volume with the relay's socket. The runner mounts it **read-only** at `/relay` in an agent job whose request asks for the relay, and in no other job (a Code node, a command, an install job); a request that asks for the relay while this is empty is refused with this setting's name. The compose file passes `OPENARTIFACT_RELAY_VOLUME` (default `openartifact-relay-socket`) to it; a second OpenArtifact on the same Docker host needs a name of its own. |

What is logged: one INFO line for each request on the logger `openartifact.relay` (first 8 characters of the execution and node ids, provider name, interface, model, status, milliseconds, bytes in and out), never a body, a header, a key or a token; the provider's key and the run's token are masked in every log line while the token lives. A refusal is a security event `relay.refused` (the reason, never the token), at most once a minute for each token.

## Logging

| Variable | Type | Default | Bounds | Meaning |
|----------|------|---------|--------|---------|
| `OPENARTIFACT_LOG_LEVEL` | choice | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` (case-insensitive) | Log level of the application and of uvicorn. Configured secrets and the values of credentials in use are masked in every line. |
| `OPENARTIFACT_LAYOUT` | path | empty | a readable YAML or JSON file | Optional order of the menus and other slots of the core registry ([ADR-131](../architecture/adr/131-core-distributions-slots-and-discovery.md)): per slot id a list of keys that come first, e.g. `openartifact.nav: [board, pipeline]`. Keys not listed follow by number, distribution name and key; keys that do not exist are ignored (INFO in the log). Read once at the start; a file that cannot be read is logged as an error and ignored. An optional `hide:` section (`hide: {slot id: [keys]}`) hides parts of the user interface their maker allows (`hidable`), e.g. `hide: {openartifact.nav: [executions]}`; a key that cannot be hidden is not applied and is a start finding. Hiding is UI only: never a security control, APIs and permissions are unchanged. `openartifact registry` shows what decided every position and what is hidden. |

## Docker Compose only

These are read by [`deploy/docker-compose.yml`](../../deploy/docker-compose.yml) for its own
substitutions (from `deploy/.env` or the shell environment). The application does not use them; they
also reach the container environment because the whole file is passed on, which is harmless.

| Variable | Default | Meaning |
|----------|---------|---------|
| `OPENARTIFACT_BIND` | `127.0.0.1` | Host address the container's port is published on. `127.0.0.1` keeps it local (reach it with an SSH port forward or a reverse proxy on the host); `0.0.0.0` opens it to the network (set a token first). |
| `OPENARTIFACT_PUBLISHED_PORT` | `2909` | Host port. |
| `OPENARTIFACT_TAG` | `latest` | Image tag for `docker compose pull` of a [released image](CI-CD.md). Building from source ignores it. |

The mapping is `BIND:PUBLISHED_PORT:OPENARTIFACT_PORT`, and the health check calls `OPENARTIFACT_PORT`, so
changing the in-container port keeps both consistent.

## Read by uvicorn, not by the application

| Variable | Default | Meaning |
|----------|---------|---------|
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | Addresses whose `X-Forwarded-*` headers uvicorn trusts. Behind a reverse proxy in another container set it to the proxy's address (or `*` if only the proxy can reach the container). Without it the application sees `http` and does not issue a `Secure` cookie. Put it into `deploy/.env` to pass it into the container. |

## What stops the start

The application refuses to start (and says why) when

- the token is shorter than 32 characters,
- a token is set and the secret key is empty, the default or shorter than 32 characters,
- a setting is out of its bounds or of the wrong type (including an unknown `OPENARTIFACT_LOG_LEVEL`
  or `OPENARTIFACT_COOKIE_SECURE`).

## Example `deploy/.env` for a server behind HTTPS

```ini
OPENARTIFACT_API_TOKEN=<openssl rand -hex 32>
OPENARTIFACT_SECRET_KEY=<another openssl rand -hex 32>
OPENARTIFACT_ALLOWED_HOSTS=oa.example.com
OPENARTIFACT_COOKIE_SECURE=true
FORWARDED_ALLOW_IPS=172.18.0.1
OPENARTIFACT_BIND=127.0.0.1
```

## Example `.env` for a local run (at the repository root)

```ini
OPENARTIFACT_DATA_DIR=./.data
OPENARTIFACT_DEBUG=true
# open mode refuses Execute Command nodes; to try them locally, either set a token and a key (>= 32 characters each) or:
# OPENARTIFACT_CODE_NODES_WITHOUT_TOKEN=true
```
