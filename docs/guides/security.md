# Security

What the application protects, against whom, with which layers, where those layers end, and what you must
do when you run it. The decisions are in [ADR-016](../architecture/adr/016-access-protection-integration-api-and-mcp.md),
[ADR-017](../architecture/adr/017-request-hardening-and-signed-sessions.md),
[ADR-023](../architecture/adr/023-safety-model-of-execution-nodes.md) and
[ADR-024](../architecture/adr/024-credential-store.md); how to report a vulnerability is in
[SECURITY.md](../../SECURITY.md).

The assistant of the application reads text written by others; what it can and cannot do about injected text is in
[The assistant and prompt injection](../security/assistant.md).

## Summary

OpenArtifact is a **single-tenant** application for one owner or one trusting team. There is one access
token and no user accounts or roles: **whoever holds the environment token or signs in can do everything**, including
writing Execute Command and Code nodes. A managed token (ADR-051) uses the application but may not manage credentials, secrets, LLM
providers or the instance's settings. Execute Command runs every job in a container of its own
([ADR-113](../architecture/adr/113-execution-runtime-with-a-container-per-job.md)): no application data, no network unless granted, its own user, ended with the job. The layers
below keep out everyone who does not hold a token, keep a malicious web page or text from acting with the token holder's
rights, and limit the damage of mistakes, untrusted *outputs* and code that turns hostile.

## Threat model

| Who or what | Assumed | What the application does about it |
|-------------|---------|------------------------------------|
| A network attacker without the token | Can reach the port | The access gate refuses everything but `/health`, the sign-in page and static files; `/api/v1` and `/mcp` are closed without a token |
| A web page open in the owner's browser | Can make the browser send requests, and rebind DNS | Cookie `SameSite=Strict`, cross-site guard, JSON-only writes, `Host` check |
| Content of artifacts, outputs, HTTP responses | Hostile text | Rendered with `textContent` only, Content-Security-Policy, secrets masked in results |
| A client that holds the token (script, agent) | Trusted as an editor | It can edit actions and run code, in the sandbox only. A managed token gets `403` on credentials, secrets, providers and instance settings. A token that may edit pipelines may use stored secrets in its nodes, and so send them where a node may go: give tokens only to what you would let edit your pipelines |
| A script of a Code node | Hostile Python | A job on the runner like Execute Command's, with a stricter policy: never a network, no secrets, no workspace, a `noexec` `/job`, at most 16 processes. A list of modules and an audit hook inside the process are depth only (section 5a, [ADR-118](../architecture/adr/118-code-node-python-without-commands.md)) |
| Code of an Execute Command node (a script that handles hostile input, a dependency it loads) | May turn hostile | A container per job (ADR-113): no `/data`, no database, no Docker socket, no network unless the operator and the node grant it, no other job, its own user, cgroup limits, removed at the end, timeout or stop |
| A node's output read by an LLM agent | May contain instructions (prompt injection) | Marked as untrusted in the API and MCP descriptions; the application cannot prevent an agent from obeying it |
| A stolen database file or backup | Can read it | Secrets are encrypted; the key is not in the database |
| A vulnerable dependency or image | Public CVEs | `pip-audit` on every pull request and weekly, Dependabot, actions pinned by SHA, hashed build backend, slim non-root image |

Out of scope today: multiple users with different rights, TLS (the reverse proxy does it), rate limiting
beyond a half-second delay for a wrong token (the proxy's job; refused sign-ins are counted at
`GET /api/security-events/refusals`, see [incident response](operations.md#security-events-and-incident-response)). Sessions are kept on the server and can be revoked one by one,
security events are recorded ([incident response](operations.md#security-events-and-incident-response)), and Execute Command
runs in a sandbox (section 5). The remaining risks are listed in arc42 chapter 11.

## The layers

### 1. Access gate (token, session)

- With `OPENARTIFACT_API_TOKEN` set (at least 32 characters; shorter stops the start), a middleware guards
  every path: pages, the browser's API, the event stream, Swagger and `/api/v1`. Open stay `/health`,
  `/login`, `/logout` and `/static/`. The MCP server at `/mcp` accepts only the bearer header.
- A request carries the token as `Authorization: Bearer <token>` or, for a browser, a session cookie from the
  sign-in page. The comparison is constant-time on bytes; a wrong token on the sign-in page costs half a
  second. A browser asking for a page is sent to the sign-in page (`/login?next=`, which keeps the path and only the query parameters that name a place of the application: `artifact`, `tab` and `workbench` with a value of their pattern, so a link to a card comes back to the card; a search or filter is never carried); everything else gets `401`.
- **Single sign-on** (OpenID Connect, ADR-043) is a second way to the same cookie, for example with Authelia. It is
  switched on by `OPENARTIFACT_OIDC_ISSUER`, `..._CLIENT_ID` and `..._CLIENT_SECRET` and **needs a list of who may
  come in** (`OPENARTIFACT_OIDC_ALLOWED_EMAILS`, `..._USERS` or `..._GROUPS`), because everyone who is in may do
  everything; without the token or without a list the start is refused. The flow uses PKCE, a state cookie used once
  and a nonce; the ID token must be signed with an asymmetric algorithm by the provider's published key and match
  issuer, audience and expiry. The provider's discovery document must keep its token, key and userinfo endpoints on
  the issuer's origin, so the client secret cannot be sent elsewhere. The API token keeps working for scripts and MCP.
- **Sessions are kept on the server** (security remediation WP-05, migration 0083). The cookie holds a random secret, never
  the token; the database keeps only its SHA-256 with the session's kind (token or SSO), the SSO subject, user name, e-mail and
  groups, the browser's User-Agent and its times. A session lets a browser in while it is not revoked, younger than
  `OPENARTIFACT_SESSION_MAX_DAYS` (30) and used within `OPENARTIFACT_SESSION_IDLE_MINUTES` (7 days; 0: no idle limit). It is
  bound to the token and the secret key: changing either ends every session. **Signing out ends the session on the server**, so
  a copy of the cookie stops working too. An SSO session is checked against `OPENARTIFACT_OIDC_ALLOWED_*` at every request: a
  person taken off the list is out at the next request (a lock at the provider is not seen: there is no refresh). The operator
  lists the active sessions (`GET /api/sessions`) and ends one (`DELETE /api/sessions/{id}`) or all others
  (`DELETE /api/sessions`). The cookie is `HttpOnly`, `SameSite=Strict`, `Secure` (and named `__Host-oa_session`) over HTTPS.
  Every browser signs in once more after the upgrade to migration 0083.
- **A closed browser signs out.** The session cookie has no `Max-Age` and no `Expires`, so it ends with the browser
  (`OPENARTIFACT_SESSION_COOKIE_PERSISTENT=true` opts back into a cookie that lasts as long as the session). Browsers that
  restore their session on start restore this cookie too; set a low `OPENARTIFACT_SESSION_IDLE_MINUTES` where that matters. A
  password manager may keep the API token from the sign-in form: on a shared machine do not let it.
- **Signing out of SSO ends the provider's session too.** The ID token of an SSO sign-in stays in the session row on the server
  (never in a cookie, a page or a log) and is cleared when the session ends. The sign-out sends the browser to the provider's
  `end_session_endpoint` with `id_token_hint` and `post_logout_redirect_uri=<public address>/login` (list that address as a
  post-logout redirect URI at the provider, for Authelia in the client's `post_logout_redirect_uris`), else to
  `OPENARTIFACT_SSO_LOGOUT_URL`, else it stays local and the sign-in page says the provider's session may still be active.
- **Who a request is** (`security.access`): the environment token (`admin`), a signed-in browser (`session`), a managed token
  (`managed`) or nobody in open mode (`open`). Only `admin` and `session` manage credentials, secrets, LLM providers and the
  instance's limits, retention and storage; a managed token gets `403` there ([Credentials](credentials.md)).
- SSO matches `OPENARTIFACT_OIDC_ALLOWED_USERS` against the user name and the subject. With providers where people can
  change their own user name, set `OPENARTIFACT_OIDC_USERS_BY_SUBJECT_ONLY=true` and list subjects (`sub`), or list verified
  e-mail addresses or groups instead (SA-17).
- **Without a token the application is open** (pages and browser API); `/api/v1` and `/mcp` still refuse
  everything. Open mode is for a local, single-user try-out on a loopback address. In open mode **Execute Command nodes are
  refused** (unless `OPENARTIFACT_CODE_NODES_WITHOUT_TOKEN=true`, a switch for local development) and
  **credentials cannot be stored**, because anyone who can reach the port could otherwise run code or read the
  secrets. The application logs a warning at start. Open mode is only for loopback: **without a token the application refuses to start
  when it does not listen on loopback** (`OPENARTIFACT_HOST` is `0.0.0.0`, `::` or another address, as in the container image); the message names
  the two ways out, a token or `OPENARTIFACT_ALLOW_OPEN_NETWORK=true` (open access on a network you trust, logged as a warning).
- Start-up refuses a token with a missing, default or shorter-than-32-character `OPENARTIFACT_SECRET_KEY`.
  The same key encrypts the credential store.

### 2. Request hardening (CSRF, Host, size, headers, CSP)

Pure ASGI middlewares around everything, including `/mcp` and Swagger (ADR-017):

- **Cross-site guard:** an unsafe method (`POST`, `PUT`, `PATCH`, `DELETE`) is refused with `403` when
  `Sec-Fetch-Site` is `cross-site` or `same-site` or `Origin` does not match `Host`; clients without those
  headers (curl, scripts, MCP) pass. An unsafe `/api/` request with a body must be `application/json`
  (`415` otherwise), which a cross-site HTML form or `no-cors` fetch cannot send.
- **Host check:** `OPENARTIFACT_ALLOWED_HOSTS`; a different `Host` gets `400` (DNS rebinding). Empty means no
  check: set it on any exposed deployment. `/health` is exempt.
- **Body limit:** `OPENARTIFACT_MAX_REQUEST_BYTES` (8 MiB by default), `413`; the sign-in form 4096 bytes.
- **Headers on every response:** `Content-Security-Policy` (`default-src 'self'`, `script-src 'self'`, no inline
  scripts, `worker-src 'none'`, `frame-ancestors 'none'`, `base-uri 'none'`, `form-action 'self'`; `style-src` still allows
  inline styles because the UI sets style attributes), `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: same-origin`, `X-Frame-Options: DENY`, `Cache-Control: no-store` (outside `/static/`; a logout adds `Clear-Site-Data: "cache"`), `Strict-Transport-Security` over HTTPS. Swagger
  (`/api/docs`) has its own policy that also allows `cdn.jsdelivr.net`; `OPENARTIFACT_DOCS_ENABLED=false` removes
  that page and with it the only policy that names a CDN.
  The logout route itself asks for the `Clear-Site-Data` header, so a `POST /logout` that a guard refuses (cross-site, wrong host) carries none. Known limit: an unhandled error on `POST /logout` is answered by the 500 handler outside `SecurityHeaders`, so that `500` carries `no-store` but no `Clear-Site-Data`. Under `/static/` only a real file of the current build is `public, max-age=31536000, immutable`; every other answer there is `no-store`.
- **Caps:** `OPENARTIFACT_MAX_CONCURRENT_RUNS` (a start above it is queued, `202`) and `OPENARTIFACT_MAX_SSE_SUBSCRIBERS` (`503`).
- **Output handling:** everything that came from a node, an artifact or a response is shown with
  `textContent`, never as HTML.

### 3. SSRF guard (HTTP node)

The HTTP node resolves the host itself, checks every address, connects to the checked address (so DNS cannot
change the answer in between), never follows redirects and ignores proxy variables. Loopback, private,
link-local and other non-public addresses are refused unless `OPENARTIFACT_HTTP_ALLOW_PRIVATE_NETWORKS=true`;
the unspecified, multicast and cloud-metadata addresses are refused always. Details and the list are in the
[execution nodes guide](execution-nodes.md#http-node). Limit: it protects what **HTTP nodes** can reach; a
Execute Command node is not behind it.

**LLM providers** go through the same guard: the connection test, the model list and every request of an Agent
node. A provider may be on any address (a model server on this host or in the internal network included), so whoever may
create providers can have the application ask such an address; a provider is saved only when that address answers in
the OpenAI format. An `http://` address needs the provider's *Allow unencrypted connection (HTTP)*, and OpenRouter's
address is fixed. `OPENARTIFACT_LLM_ALLOW_PRIVATE_NETWORKS` now governs the tools of an agent only. The
**tools of an agent** (MCP Client, Postgres Tool) use the same guard and the same two switches (the tool's
*Private network* and the operator's); an Execute Command Tool runs under the Execute Command node's rules. The **HTTP Request tool** and the search nodes
(Tavily Search, Keenable Search) use the guard but are never given a private address: the HTTP Request tool has no switch for it, and the operator's switch does not open it ([ADR-117](../architecture/adr/117-web-research-tools-and-a-read-only-http-tool.md)).

**What an agent's tools may do** is what the model decides within what you offer: a tool's answer and an MCP server's
tool descriptions are text from outside and can steer the model. Offer only the tools an agent needs (for GitHub:
*Tools to include: selected* with the read tools), keep tokens to the scopes the agent needs, and remember that there is
no approval step before a tool call. Model values are filled in after the references, so a model cannot reach a secret
by writing `${secret:...}`; the run's secret values are masked in tool answers before the model reads them.

**GitHub and Postgres (ADR-041, ADR-104).** The *GitHub node* reads, and writes only what a switch of its group allows
(*Allow comments*, *issues*, *pull requests*, *reviews*, *files*, *releases*, *invitations*, *branches*, each off by default; an
invitation gives at most *maintain*); it never merges or
closes a pull request. A branch it moves is a fast-forward only (never forced), and it never moves or deletes the default
branch of the repository or a name on the operator's list `OPENARTIFACT_EXTERNAL_AGENTS_PROTECTED_BRANCHES`
([ADR-104](../architecture/adr/104-github-node-writes-behind-a-switch-per-group.md), update of 2026-12-13). Give its token only the scopes the flow needs, best a fine-grained token on
one repository. The *Postgres node* and *Postgres Tool* run one
statement with the values as bound parameters, never as SQL text, and read-only by the database's own enforcement unless
*Allow changes* is on; that enforcement is the transaction mode and does not stop a function with a side effect outside the transaction, so
connect with a role that has read rights only (for a read-only node, and in any case only the privileges the statement needs), and with TLS (`?sslmode=require`) beyond a trusted network. The connection URL is a secret; it
and its password are masked in results, history and logs, and error texts never contain the URL, the user or the
address. Connections go through the HTTP node's address guard (metadata addresses never, private ones only with both
switches). Rows and answers are data from outside, like every node output. A Postgres Tool with *Allow changes* lets the
model run a statement *you* wrote with the values *it* chooses: offer it only for statements where that is acceptable.

**What an Agent node sends.** Everything a node maps into an agent's input goes to the provider and is stored in
the step ("Request"). The provider's key is masked in results and logs and is never in a snapshot; other sensitive
text (a value in a variable, a card parameter, an earlier node's output) is **not** recognised. Secrets cannot be
mapped into an input. An answer is text from outside, like every node output. A node's requests are bounded by its *Max rounds*
(`max_iterations`, default 100, at most 500) and its total time limit (default 900 s, at most 1800 s); an optional token
budget ends it earlier. There is no cost budget for the whole instance. See [Agents and LLM providers](agents.md).

### 4. Credential store

Named secrets, AES-256-GCM, key derived from `OPENARTIFACT_SECRET_KEY`, referenced by name, resolved only
when a node runs and masked in results and logs. Needs a token and a key. The masking is by value and cannot
catch a deliberate leak; a node that can read a secret can always exfiltrate it. See
[Credentials](credentials.md).

**A secret typed into a node.** The check before a publication (ADR-082) warns when a text of a node holds the value of a stored credential
(it names the credential and the node, never the text) or looks like a token, a key or a password: GitHub, `sk-…`, AWS, Slack and Google
keys, private keys, an `Authorization: Bearer …` line, `password=`-style assignments in HTTP and code nodes ([ADR-101](../architecture/adr/101-plaintext-secret-warning-and-start-messages.md)).
The value of a stored credential and a known token shape are **errors that block a publication** (409 `secret_in_plaintext`, also when the findings are
acknowledged), and a text with a token shape is **refused when a setting is saved**, so the draft never holds it; a bearer line and a `password=`
assignment stay warnings the owner confirms ([ADR-102](../architecture/adr/102-secrets-only-through-credentials.md)). References (`${secret:NAME}`,
`${input.x}`) and obvious placeholders are not flagged, and the check compares the stored values on the server without returning or logging them.
The only place for a secret is the credential store; a node refers to it by name.

**Artifact fields** (`${card.NAME}`, ADR-044) are plain user data: stored as they are in
`tasks.field_values`, copied into the context of every execution, never masked. Do not put credentials in them; a
`${secret:NAME}` written into a parameter stays that text (a replaced value is never scanned again) and is not
resolved. They are validated when saved (kinds, limits, 4 KiB in total) and, like any value from outside, pasted
literally into requests (percent-encoded in a URL), never evaluated.

The **run context** (variables and the results of the nodes that ran, stored with the execution, shown in the
History and read by later nodes) is built from the results *after* secret masking, so a secret a node printed is
`***` there and in the `context.json` the next Execute Command node gets. A secret used in an HTTP node's request does not enter
it. Context values are text from outside (responses, script output): `${node...}` and `${var...}` references paste
them literally, never evaluate them and never search them for references again (no injection into the secret
references or the URL: in a URL they are percent-encoded and never allowed in the scheme or host). The context is
never logged (only ids and sizes). A node that is allowed to read a secret can still leak it into a variable on
purpose, like anywhere else. `${secret:NAME}` is refused in the conditions of If and Switch nodes: a branch could reveal a secret bit by bit; the context is their only source. `context.json` is a temporary file in the node's own temporary directory.

### 5. Execute Command: a container per job, and its honest limits

An Execute Command node (and the Execute Command Tool of an agent) runs arbitrary shell or Python text from an action
definition. With the default runtime (`OPENARTIFACT_CODE_RUNTIME=sandbox`, [ADR-113](../architecture/adr/113-execution-runtime-with-a-container-per-job.md)) every job runs in a
container of its own, started by the compose service `runner` ([deploy/README.md](../../deploy/README.md#the-runner-execute-command-adr-113)):

- **No application data:** no `/data` volume, no database, no Docker socket, no runner socket; `/data` of the image is empty
  and closed (`0700`).
- **No network** unless the operator allows it (`OPENARTIFACT_CODE_NETWORK_ALLOWED`) *and* offers a Docker network to jobs
  (`OPENARTIFACT_RUNNER_NETWORK`) *and* the node asks for it (*Network access*); never the application's network.
- **Its own user** (a random uid from 200000 to 299999), its own PID, mount, IPC and UTS namespaces, a read-only root, no
  capabilities, `no-new-privileges`, an init as PID 1; it cannot see or signal the application or another job.
- **Its own private `/job`** (tmpfs) with the script and `context.json`; the environment holds only `PATH`, `LANG`, `HOME`
  and the secrets the node lists. Secrets and context come on the container's stdin, never in its definition; Docker keeps no
  log of the job.
- **Limits per job** as cgroup limits (memory without swap, processes, CPUs) and ulimits (file size, open files, CPU time);
  a wall-clock timeout (default 30 s, at most 600 s). Output is capped.
- **Its lifetime is the node's:** the container is removed when the job ends, times out or its run is stopped, so no process
  survives it (also not one started with `setsid`); a runner that starts removes what an earlier one left, and a sweep removes
  any job container past its deadline.
- **Workspaces** (host directories under `/workspace`) exist only as the operator names them in the runner
  (`OPENARTIFACT_RUNNER_WORKSPACES`), read only or read-write; a node names one, never a path.
- Without a reachable runner the node fails; it never falls back to running the code in the application.
- The node is **off by default** (ADR-075): `OPENARTIFACT_CODE_NODES_ENABLED=true` switches it on.

What it does **not** do:

- The **runner** holds the Docker socket: whoever controls it controls the host. It has no network, no capabilities, a
  read-only root and none of `deploy/.env`, and builds every container from constants; a request only names the job.
- A job with **network access** reaches whatever the named Docker network reaches. A job with a **read-write workspace**
  changes it for later jobs too.
- A job can print or (with network) send the secrets it was given; masking only finds known forms of a value.
- **Kernel exploits** against the container boundary are not covered (a gVisor runtime for job containers is a possible
  later step).
- `OPENARTIFACT_CODE_RUNTIME=unsandboxed` runs the code as a child of the application with its rights over the database,
  the network and its processes (rlimits, a process group and `PR_SET_DUMPABLE=0` only): for development and tests, never on
  a reachable instance. The start warns.

### 5a. Code node: Python in a job with nothing to reach

A Code node ([ADR-118](../architecture/adr/118-code-node-python-without-commands.md), kind `script`) runs Python on the same runner and with the same container hardening as section 5, with a stricter policy.
It has **no commands** (no shell, no `subprocess`), and **no setting** for a network, a workspace, secrets or a language: the policy ignores a stored one, the runner refuses a request that asks, and the container's network mode is `none` whatever
the request says. Its `/job` is `noexec` and its working directory is an empty private directory; it has at most 16 processes and threads. It never runs in the unsandboxed runtime: without a reachable runner it fails.
The switch is `OPENARTIFACT_CODE_SCRIPTS_ENABLED` (**on** by default, because it cannot start programs, reach a network or hold a secret; `false` forbids it). Like Execute Command it is refused in open mode.

- **The boundary is the container:** what the table of section 5 says (no application data, no database, no sockets, a random uid, its own namespaces, a read-only root, cgroup limits, removal at the end).
- **Depth, not a boundary:** inside the process the script host (`openartifact/runtime/script_host.py`) lets only a list of standard modules be imported, lets `open` open files in the working directory only, and installs an audit hook that refuses
  starting a program, `fork`, `exec`, every socket and `ctypes` event, files outside the working directory and the loading of code that is not the standard library. These layers turn a mistake into a clear error and force an attacker to do more than `import os`;
  **Python cannot be locked from the inside**, and a way round them is stopped by the container only. Do not rely on them for anything the container does not already stop.
- **The result is checked by the application**, never by the container: at most 50 files, 1 MiB each, 5 MiB together, text only, relative plain paths without `..`; `data` at most 1 Mi characters. The files are kept only as described next.
- **The files of an execution** ([ADR-119](../architecture/adr/119-files-of-an-execution-and-input-files-for-the-code-node.md)): what a Code node returns in `result["files"]` is kept in the database table `run_files` for the one execution that made it and removed when it ends (done, failed, stopped, a restart, a question to a person; once more when the job ends, for what a crash left when the application starts, and with the execution by `CASCADE`).
  It is zlib-compressed text in a blob that is never run and **not encrypted**: the outputs of the steps and the comments are in the same database in clear text, so encrypting only the files would protect nothing, and an encrypted database as a whole covers them. The limits (50 files, 1 MiB, 5 MiB per node, 50 MiB per execution; `OPENARTIFACT_RUN_FILES_*`) and the path rules keep a script from filling it.
- **Input files** reach a Code node as names and texts in the request to the runner (the runner still chooses no image, path, mount or option); the entry places them under `in/` of the working directory (`0400`, folders `0500`, `O_EXCL | O_NOFOLLOW`) and the audit hook refuses every write there. The container's hardening is unchanged. 50 files and 2 MiB.
- **The text of a file is input like any other.** A page, a comment or a script can have put instructions for a model into a file. Where the text goes into an agent node's settings it is marked as data, not instructions; that lowers the risk and does not remove it. Do not give an agent that can write to the outside world a file you did not make yourself without a guard.
- **Not covered:** kernel or runtime exploits against the container (as in section 5), use of CPU, memory and time up to the limits, the runner's own Docker socket.

### 5a2. The SQLite node of a guard action reads only what a view gives

The SQLite node and tool (ADR-068) read the application's database through the `v_guard_*` views only. The boundary is in the database connection: the file is opened read-only, an authorizer
refuses everything but reads, and the listed views are made again for that one connection as internal views under random names, so that a statement that defines a name like a view
(`WITH v_guard_tool_calls AS (SELECT detail FROM run_node_results) ...`) cannot read what the view uses inside (card #431: that statement used to return prompts, arguments and results). Such a
statement is refused with a clear message; aliases, `main.`, `sqlite_master`, `json_each` over columns, `ATTACH`, `PRAGMA`, load functions, `RETURNING`, `EXPLAIN` and several statements are refused too
(`tests/test_sqlite_shadow.py`). What remains: a count of a table shows how many rows there are, and an author who chooses the data source with the content of agents reads text from outside.

### 5b. Loops: For Each, Repeat and resources

A [For Each](execution-nodes.md#for-each) ([ADR-121](../architecture/adr/121-for-each-as-a-branch-with-a-back-edge.md)) multiplies what its branch does: an HTTP call, an agent request (and its cost), a write, for every item. What holds it in:

- **It cannot run for ever.** The list has at most `list_max_items` items (200 by default, the operator lowers it), the loop has its own *Longest time* (60 minutes by default, between two items), the run has its step limit (`max_steps`) and its time limit, an interval guard watches a node of the branch like any other. A node in the branch that hangs is limited by its own time limit.
  Items go **one after the other**; there is no parallel run of a branch, so the load is that of one request at a time.
- **An item is data from outside.** It is put in and never read again, so a `${secret:...}` or `${var...}` inside an item stays that text. The texts a loop collects are marked as data for an agent by default (`fence: untrusted`: every text between two lines that say it is not an instruction); that lowers the risk of a hidden instruction, it does not remove it.
- **An item in a URL path** keeps its `/` and is refused with `..`, `.`, a first `/` or `\` or a control character, so a list that came from a model or a web page cannot climb out of the path the author wrote. The host stays fixed and the checks of the HTTP node (private networks, redirects, the dot segments) apply to every round.
- **Secrets are resolved and masked in every round** by the node that uses them, as everywhere; `list` and `collect` take no secret. A round shares the run context with the others: there is **no isolation per item** (a variable an item set is seen by the next one).
- **Sizes:** what is collected is at most 32 KiB, an item at most 16 KiB, a list at most 32 KiB as JSON; more fails with `limit_reached` or, where the author chose it, is cut and marked.
- **No question inside a loop**, no state on disk: a restart or stop ends the run.

A [Repeat](execution-nodes.md#repeat) ([ADR-122](../architecture/adr/122-repeat-rounds-the-progress-rule-and-the-limit.md)) repeats what its branch does (an agent request and its cost, a write) round after round, so it is bounded in a way that needs no care of the author: **it always has a limit of rounds** (*Most rounds*, 5 by default, at most 100; there is no "unlimited"), the operator lowers it for all Repeats with `loop_max_rounds` (*Settings > Personal > Execution*, API `PUT /api/settings/run-limits`, frozen in the snapshot of an execution), *Longest time* (60 minutes by default, between two rounds), the step limit and the time limit of the run and, where the author sets a *Progress measure*, the rule for the marginal gain, which ends a loop that no longer gets better. A loop that never reaches its condition ends at its limit with a clear message (the error kind `limit_reached`) and not in a silent dead end. The *Progress measure* is read as a number and nothing else (a text that is not a plain number fails the node), and it takes no secret. A branch that is wired back to *Start* instead of *Next round*, or a cycle through nodes without a Repeat, is not a loop with a counter: only the step limit ends it.

The [Workbench](execution-nodes.md#workbench-node) ([ADR-123](../architecture/adr/123-the-workbench-of-a-card.md)) keeps files only when a node says so, and only text (UTF-8, no NUL, no binary), within three limits per execution that you set and that are frozen with the execution; a `${secret:...}` is refused in its settings. What a file holds is **untrusted**: a run made it, possibly from an HTTP answer or an agent. The explorer shows it as plain text, the download is an attachment of the type `text/plain` and never a page, and the text is never run. The content is compressed and **not encrypted**: do not keep a secret in a file. A file goes with its execution, with its card or by the days after archiving that you set.

**Uploading a file** (card #368) is something only the signed-in browser does: the route refuses a request with a Bearer header (`403`), is not on `/api/v1`, not in MCP, and the assistant has no tool for it (it only reads). The server judges the **bytes**, not the name: valid UTF-8 without NUL, so a PDF, an image or any binary is refused, and so is a draw.io file with a compressed diagram; the file is never run and is shown only as plain text. A name that is taken is refused (nothing is overwritten) and the window asks for another. The limits of the Workbench hold. Every upload and every removal of an upload is a security event (`workbench.upload`, `workbench.upload_remove`: the number of the card, the name and the size, never the content; a refused upload is an event with its reason). A node cannot replace or remove a file the user uploaded; an upload belongs to the card, so deleting executions never removes it.

**Persisting a file of a run** (card #631, [ADR-179](../architecture/adr/179-a-file-of-a-run-the-user-persists-in-the-workbench.md)) is browser-only in the same way (`403` for a Bearer header, not on `/api/v1`, not in MCP or the assistant). A persisted file belongs to the card like an upload: a node cannot replace or remove it, deleting executions never removes it, and it shares the limits of the uploads. A file of an execution that has not ended cannot be persisted, so a click never makes a running node fail. Every persisted file is a security event `workbench.persist` (the number of the card, the name, the size, the execution and the node, never the content; a refusal with its reason), and its removal `workbench.persisted_remove`.

### 5c. External coding agents: a trust boundary, not a sandbox for the network

An agent with an external runtime ([ADR-116](../architecture/adr/116-external-coding-agents-through-the-runner.md), [Agents](agents.md#the-runtime-of-an-agent-adr-116-addendum-2)) runs a coding-agent CLI in a runner job with the hardening of section 5. Its job may have network access
(`OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED`, off by default), and then the network is **not filtered**: with an **own connection** (a free address and the name of a secret) the model key is in the environment of the CLI process, the job can send it
and anything else it can read to the internet, and it can reach services of the Docker host. A repository the agent reads, or a card text in its prompt, can carry instructions that steer it.
Use external agents **only on repositories you trust**; the git token goes only to the host of its credential. See [deploy/README.md](../../deploy/README.md#external-coding-agents-adr-116).

What limits the damage of a leaked model key is the key itself: store a **virtual key with a budget and an expiry** as the agent's credential
(see [Operate the Docker deployment](operations.md#a-model-key-with-a-budget-and-an-expiry-litellm)), never a master key or a long-lived one.

**A provider that OpenArtifact keeps: the key is not in the job** ([ADR-184](../architecture/adr/184-a-provider-maintained-in-the-application-serves-external-agents-through-a-relay.md), status proposed). An agent that chooses a provider under *LLM providers* reaches its model through the **relay**, a second, small listener of the application. The job holds a **token for this run** instead of the key, the CLI calls the relay with it, and the application puts the provider's key on the call. The key is not in the job's order, its program, its environment, its output or its logs, and the relay masks it in an error answer of the provider. Only a provider that is kept in the application works this way; an own connection is unchanged and keeps the key in the job, so the advice about a key with a budget and an expiry holds for it.

What the token is worth:

- **One run, one provider, one interface, one model.** It lives for the job's time limit and a grace (`OPENARTIFACT_RELAY_DEADLINE_GRACE_SECONDS`, 120 s), only in the memory of the application, and ends with the run: a pass, a failure, a stop, a restart. It is `oar_` and 256 bits of randomness; only its hash is looked up.
- **Three paths and one method each, and each for its own interface.** `POST /v1/chat/completions`, `POST /v1/messages` and `POST /v1/messages/count_tokens` go to the stored address of the provider; the relay answers `GET /v1/models` itself with the one model of the run. A token for one interface is refused on the paths of the other. Every other path, the provider's management paths and a different model name are refused, so the agent chooses neither host nor path upstream. The request is passed as it came; only the credential is replaced.
- **Bounded.** Requests in flight, requests a minute and in all, bytes of request and of answer, and the silence of a stream are limited per run and for the relay (`OPENARTIFACT_RELAY_*`, [configuration](configuration.md#relay-of-model-calls)); a token that is refused 20 times is revoked.
- **Stolen out of the job it opens nothing.** The only listener that accepts it is a Unix socket that exists inside agent jobs of this host. Inside the job it is worth the run's remaining budget on one model of one provider; a key in the job would be worth more, because it works anywhere until its own budget or expiry.

**The way in opens no network.** The socket is in the named volume `relay-socket`, which the application makes and the runner shows **read-only** to agent jobs that ask for the relay, and to no other job; a small bridge in the job copies bytes between a loopback port and the socket. `enable_icc` stays off, the egress profile needs no entry for a model server, and the ports, the firewall and the model server of the host are not touched. The relay serves no page and no API of the application; the access gate does not apply to it, only a valid token does.

**What stays as it is.** The relay takes the model key out of the job; it does not stop an agent that reads a hostile text from sending what it can read in the repository to a host that is allowed or to the git host, so **only trusted repositories** stay the rule. The agent may spend on the model of its run within the limits above.

**What you can see.** The step of such a run shows the provider and the interface and the counters of the run (`detail.relay`: requests, refused, bytes in and out; numbers only, [handbook](../handbook/agents-external-gateway.md#what-the-relay-is-and-what-a-step-shows)). The log of the application has one line for each request on the logger `openartifact.relay` (the provider, the model, the status, the bytes; never a body, a header, a key or a token). A request the relay refuses is a security event `relay.refused` with its reason, never the token, at most once a minute for a run.
The way out of the job can be closed to a list of hosts with the [egress proxy](#5e-the-egress-proxy-agent-jobs-reach-a-list-of-hosts-and-nothing-else-optional) (5e) and the host's own services with it or with [rules of the host](#5d-closing-the-docker-host-to-agent-jobs-rules-of-the-host) (5d).

### 5d. Closing the Docker host to agent jobs: rules of the host

A job on the agents network reaches the services of the Docker host on the network's gateway address (`sshd`, a database, the Docker API if
it listens on TCP), because that address belongs to the host. `enable_icc: false` does not change it. The rules below close the host and leave **one**
port open, the one of a model server on the host (here LiteLLM on `4000`). They are the operator's: they live on the host, outside compose,
and **OpenArtifact does not set them**. They are an example that was written from Docker's documented chain order and **not applied on a host
by the author**: read them, adapt the port and the name, and try them on a host where you can reach the console.

First give the network a bridge name that stays: start with
[`deploy/docker-compose.agents-bridge.example.yml`](../../deploy/docker-compose.agents-bridge.example.yml) (opt-in; the shipped compose file is
unchanged). The examples use its default name, `oa-agents`.

A packet a job sends to the gateway address is for the host itself: it runs through the `INPUT` chain. A packet to any other address runs through
`FORWARD`, where Docker first asks the chain `DOCKER-USER`, the one place for rules that Docker does not rewrite.

```bash
# the host's answers to connections a job opened (the model server's reply)
iptables -I INPUT 1 -i oa-agents -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
# the one host service jobs may use: the model server
iptables -I INPUT 2 -i oa-agents -p tcp --dport 4000 -j ACCEPT
# everything else a job sends to the host itself
iptables -I INPUT 3 -i oa-agents -j DROP
# the machines behind the host (the local network, other private ranges) are not for jobs; the public internet stays open
iptables -I DOCKER-USER 1 -i oa-agents -d 10.0.0.0/8 -j DROP
iptables -I DOCKER-USER 1 -i oa-agents -d 172.16.0.0/12 -j DROP
iptables -I DOCKER-USER 1 -i oa-agents -d 192.168.0.0/16 -j DROP
```

What to know before you use them:

- The rules are lost at a reboot unless your distribution keeps them (`iptables-persistent`, `netfilter-persistent`, a unit of your own). On a host with
  `nftables` as the firewall, the `iptables` command is usually the `iptables-nft` translation and takes the same lines; a host with `firewalld`
  or `ufw` has its own way to add them.
- A name server in a private range (a router, `systemd-resolved` on the host's address) may be needed by the jobs and is then closed by the three `DOCKER-USER`
  lines (or by the `INPUT` rule, when it runs on the host): insert an `ACCEPT` for that address and port 53 at position 1 of the chain. Whether it is needed on your host was not tried.
- The jobs still reach the whole public internet, and with an own connection the model key is still in the job: the rules close the host, not the way out
  (see [5c](#5c-external-coding-agents-a-trust-boundary-not-a-sandbox-for-the-network) and the key with a budget and an expiry). A provider that OpenArtifact keeps needs no port of a model server open in these rules: the job reaches it through the relay, over a socket.

### 5e. The egress proxy: agent jobs reach a list of hosts and nothing else (optional)

The compose profile `egress` (off by default; nothing changes for an installation that does not switch it on) puts agent and install jobs on an **internal**
network with **no address of the Docker host on it**, and one proxy in that network, Squid, which is their only way out. The proxy lets a job
through to the hosts of the operator's list, `deploy/egress/allow.txt`, and to nothing else. The runner gives such a job the proxy variables
(`HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY`, lower case too), and the job script hands them to every process it starts, git and the CLI. Switching it on
and the list: [deploy/README.md](../../deploy/README.md#the-egress-proxy-optional).

**What it closes:**

- **The internet except the list.** The network has no route out. A connection without the proxy fails (`Network is unreachable`), and a job cannot
  resolve a name: Docker's resolver answers for container names only in an internal network, so there is no DNS to tunnel through. A request to the proxy for a host that is
  not on the list is answered `403`; the proxy sees the host and the port of a connection (`CONNECT github.com:443`), never its content.
- **The services of the Docker host** (`sshd`, a database, the Docker API on TCP). On an ordinary internal network the host still has an address on the bridge, and its
  services answer there (tried: `sshd` answered on an internal network); `gateway_mode_ipv4: isolated` takes that address away, and the job has no route to any address of the host. The one
  exception is an entry you write: `host.docker.internal:4000` for a model server on the host opens that port, as a request of the proxy, and no other.
- **A name that points inwards.** An entry without a port is refused when its name resolves to a private or local address, so a listed name cannot be used to reach the host or the
  local network.

**What stays open**, with the profile and without it:

- **A listed target is a way out.** The agent can send data to the model provider (with a key of its own from an injected text, into an account of the attacker) or write content into the git
  host as far as the token reaches (a new branch is the intention, but its content and commit messages are not). The list makes the surface smaller; it does not close it.
- **With an own connection the model key stays readable in the job.** The profile only stops it from going to a foreign target. What limits a leaked key is its budget and expiry
  ([a model key with a budget and an expiry](operations.md#a-model-key-with-a-budget-and-an-expiry-litellm)). With a provider that OpenArtifact keeps the job holds only the token of its run ([5c](#5c-external-coding-agents-a-trust-boundary-not-a-sandbox-for-the-network)); the model leaves the job on the relay's socket, so the allow-list needs no entry for the provider's host, and what the run still needs from the network is git and the start-up requests of the CLI.
- **Commits on the branch of the run**, if manipulated, are not a matter of the network: the approval of changes and the branch protection of the repository are.
- **The proxy does not open TLS.** It sees a host name and a port, not paths or content. A host of the list that serves other customers' content too (a CDN) is a way out to all of them.
- **Jobs see each other.** The jobs and the proxy talk in one network, so the option that keeps two jobs apart (`enable_icc: false`) is off here: with it on, a job could not reach the proxy either (tried).
  The jobs of one operator share the network; a job could scan the range and speak to a service another job started. Closing that needs a network for each job (see ADR-116), which the runner does not make.
- **The proxy is one more container** that must run and whose list must be kept: a new git host is an entry and `docker compose restart egress-proxy`.

Without the profile, 5c and 5d hold as they are. The tests of the boundary (`tests/sandbox/test_egress.py`): a listed target is reached, a target that is not on the list, an address of the host and the
internet without the proxy are not.

### 6. Container hardening

The Docker image runs as a non-root user (uid 1000) with `/app` owned by root; the compose file
(`deploy/docker-compose.yml`) adds a read-only root file system with a tmpfs `/tmp` (Execute Command nodes need it),
`cap_drop: ALL`, `no-new-privileges`, a process limit and a memory limit, and publishes the port on
`127.0.0.1` only by default. The only writable persistent place is the `/data` volume. The CI smoke test starts
the image in exactly this shape. Inside the container the application listens on every address (the image sets
`OPENARTIFACT_HOST=0.0.0.0` itself); a start by hand listens on `127.0.0.1` by default, so it is reachable from the local machine only
until the operator sets `OPENARTIFACT_HOST` deliberately ([ADR-101](../architecture/adr/101-plaintext-secret-warning-and-start-messages.md)). A compromised Execute Command node is therefore confined to the container, not to the
host, as far as the container runtime enforces it.

### The start reports weak settings and misspelled names

The weak-but-allowed settings of `Settings.security_warnings()` (a token or secret key with fewer than 8 different characters, a token without
`OPENARTIFACT_ALLOWED_HOSTS`) and every `OPENARTIFACT_*` name that is not a setting (a typo such as `OPENARTIFACT_API_TOCKEN` silently changes nothing) are
**startup findings**: logged at every start, written to the security events (`startup.finding`, names only) when new, and shown in a window on the next page until a signed-in browser acknowledges them
([operations](operations.md#findings-at-start), [ADR-101](../architecture/adr/101-plaintext-secret-warning-and-start-messages.md) addendum 2). A value is never part of a finding. A data directory the
application cannot write is not a finding but stops the start (exit code 2).

## What the owner of a deployment must do

1. **Set a token and a key**: `OPENARTIFACT_API_TOKEN` and `OPENARTIFACT_SECRET_KEY`, each at least 32
   characters from `openssl rand -hex 32`, different from each other. Never run an exposed instance in open
   mode.
2. **Terminate TLS** at a reverse proxy and follow the [reverse proxy guide](reverse-proxy.md): forward
   `Host` and `X-Forwarded-Proto`, set `FORWARDED_ALLOW_IPS`, `OPENARTIFACT_COOKIE_SECURE=true`, and ask the
   proxy for rate limiting if the service is reachable from the internet.
3. **Set `OPENARTIFACT_ALLOWED_HOSTS`** to your host names.
4. **Keep the bind local** (`OPENARTIFACT_BIND=127.0.0.1`, the default) unless a proxy on another host needs
   to reach it; open it to a network only with the token and TLS in place.
5. **Hand out the token as you would shell access.** Anyone or any agent with it can run code. Use separate
   instances for separate trust levels; there are no per-client tokens.
6. **Decide about Execute Command nodes.** They are off unless `OPENARTIFACT_CODE_NODES_ENABLED=true`: leave it off if nobody needs them. If they are
   needed, keep the compose hardening (read-only, no capabilities, limits), do not mount the Docker socket or
   host paths into the container, and keep anything valuable off the machine or network the container can
   reach.
7. **Keep the private-network switch off** (`OPENARTIFACT_HTTP_ALLOW_PRIVATE_NETWORKS=false`) unless HTTP nodes
   must call your own services.
8. **Protect the key and the data**: back up the data volume and the secret key separately; never commit
   `deploy/.env`. Changing the key makes every stored credential unreadable ([Credentials](credentials.md)).
9. **Treat outputs as untrusted** when an LLM agent reads them (MCP, API): an HTTP response or a program's
   output can contain instructions.
10. **Update.** Track releases; the repository runs a weekly dependency audit and Dependabot, and the image
    is rebuilt on release. Report vulnerabilities as described in [SECURITY.md](../../SECURITY.md).

See also the [configuration reference](configuration.md) for every setting named here.
