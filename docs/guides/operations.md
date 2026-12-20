# Operate the Docker deployment

All commands run from the repository root and use the compose file
[`deploy/docker-compose.yml`](../../deploy/docker-compose.yml). Its service is called `openartifact`;
no `container_name` is set, so address the container through `docker compose`, not `docker inspect openartifact`.

```bash
alias oa='docker compose -f deploy/docker-compose.yml'   # shorthand for this page
```

## Reaching another container (LiteLLM, a local model server)

A provider at `http://litellm:4000/v1` works only when OpenArtifact and that container share a Docker network; the
connection test otherwise says *The host name could not be resolved*. Copy
[`deploy/docker-compose.network.example.yml`](../../deploy/docker-compose.network.example.yml) to
`deploy/docker-compose.override.yml` (git-ignored), set the network's name (`docker network ls`) and start with both files:

```bash
docker compose -f deploy/docker-compose.yml -f deploy/docker-compose.override.yml up -d --build
```

A command with only `-f deploy/docker-compose.yml` (the `oa` alias above) **leaves the override out**, and the container loses
the network on its next recreate. A service on the host itself needs no network: use `http://host.docker.internal:PORT/v1`.

## A model key with a budget and an expiry (LiteLLM)

An external coding agent with an **own connection** holds its model key in the environment of the CLI, and the agent can read it
([Security](security.md#5c-external-coding-agents-a-trust-boundary-not-a-sandbox-for-the-network)); with a provider that OpenArtifact keeps, the key stays in the application and the job holds only the token of its run, so this section is about the own connection. A network filter only limits where
a leaked key can be sent; a **short-lived key with a spending limit** limits what it is worth when it has leaked. If the agents reach the model
through a LiteLLM proxy, do not store the proxy's master key or a long-lived key as the agent's credential: make a virtual key for this use
and store that one under Credentials.

```bash
curl -s http://LITELLM_HOST:4000/key/generate \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H "Content-Type: application/json" \
  -d '{"key_alias": "openartifact-agents", "duration": "24h", "max_budget": 5.0, "models": ["MODEL_NAME"], "max_parallel_requests": 4}'
```

What was checked, in the source of the image `ghcr.io/berriai/litellm:v1.100.0` (`deploy/` pins no LiteLLM version, because the proxy is not part of this compose file):

- `POST /key/generate` takes `duration` (`30s`, `30m`, `24h`, `7d`, `2w`, `1mo`; the key expires that long after it was made), `max_budget` (the
  spend at which the key is refused), `budget_duration` (the budget is reset after that time), `models` (the model names the key may use),
  `rpm_limit`, `tpm_limit` and `max_parallel_requests`.
- The endpoint needs the proxy's master key and a database behind the proxy (without one it answers that `DATABASE_URL` must be set).

What was **not checked**: a real key against a running proxy (only the source was read), how the Anthropic-style requests of Claude Code
and the OpenAI-style requests of OpenCode are counted against `max_budget` for each model, and the behaviour of other LiteLLM versions. Test a key with
`openartifact external ping` and a low `max_budget` before you rely on it.

Nothing renews the key: when it expires, the agent's jobs fail with the model server's refusal, and the operator makes a new key and replaces the
credential. A key made for each run by the application is not built.

## First start

```bash
cp deploy/.env.example deploy/.env      # required: the compose file reads deploy/.env
# edit deploy/.env: set OPENARTIFACT_API_TOKEN and OPENARTIFACT_SECRET_KEY (see integration.md)
oa up -d --build
oa ps                                   # STATUS shows (healthy) after the start period (30 s)
curl http://localhost:2909/health
```

The container is published on `127.0.0.1:2909` only. See the [configuration reference](configuration.md)
for `OPENARTIFACT_BIND` and `OPENARTIFACT_PUBLISHED_PORT`, and [Reverse proxy](reverse-proxy.md) for
reaching it from other machines.

### Reaching a loopback-only instance from another machine

With the default `OPENARTIFACT_BIND=127.0.0.1` nothing else on the network can connect. Without a
reverse proxy, an SSH port forward gives you access from your workstation and needs no open port:

```bash
ssh -L 2909:127.0.0.1:2909 user@server      # then open http://localhost:2909 locally
```

Setting `OPENARTIFACT_BIND=0.0.0.0` is the alternative; it requires a token and, outside a trusted
network, TLS ([Reverse proxy](reverse-proxy.md)). Docker's published ports bypass host firewalls that
filter in the `INPUT` chain; do not rely on such a firewall to protect a `0.0.0.0` binding.

Inside the container the application listens on `0.0.0.0` (the image sets `OPENARTIFACT_HOST` itself, or the published port would not
arrive); what reaches the outside is decided by `OPENARTIFACT_BIND`. A **native start** (`openartifact`) listens on `127.0.0.1` by default;
if it must be reachable from the network, set `OPENARTIFACT_HOST` explicitly, set a token first and put a proxy with TLS in front.
The application does not start on an address other than loopback without a token (the container image included), unless
`OPENARTIFACT_ALLOW_OPEN_NETWORK=true` says that open access is meant; the message names both.

## Start messages

The `openartifact` command checks three things before it starts the server and says what is wrong in a sentence, with exit code 2
([ADR-101](../architecture/adr/101-plaintext-secret-warning-and-start-messages.md)):

- **The data directory cannot be written:** *The data directory /data is not writable for this user. Fix its permissions or set
  `OPENARTIFACT_DATA_DIR` to a directory the application may write to.* (A directory that does not exist yet is judged by the one it would be made in.)
- **The port is taken:** *Port 2909 is already in use on 127.0.0.1. Another program (maybe another OpenArtifact) uses it. Stop it or set
  `OPENARTIFACT_PORT` to a free port.*
- **The database is not at the revision of the code:** *The database is not up to date (revision X, expected Y). Run: `alembic upgrade head`*, or,
  when the file is newer than the code, *The database comes from a newer version of OpenArtifact …*. When another distribution brings a migration chain of its own, the same is said for that chain (*… for the migration chain 'x' … Run: `python -m openartifact.migrate`*).

A data directory without a database file is a new installation and passes. The Docker image migrates before it starts, so the check
always passes there. The lock of the data directory ([One process, one volume](#one-process-one-volume)) is taken by the application itself
after these checks; a second process for the same directory usually stops at the port first.

## Findings at start

What is wrong or weak but does not stop the start is a **finding** (card #295,
[ADR-101](../architecture/adr/101-plaintext-secret-warning-and-start-messages.md) addendum 2): a name with the prefix `OPENARTIFACT_` in the
environment or in `.env` that is not a setting (*`OPENARTIFACT_API_TOCKEN` is not a setting of OpenArtifact and is ignored. Did you mean `OPENARTIFACT_API_TOKEN`?*;
the names of the compose file and of the runner are known), a security warning of the settings (a token or key with few different characters, a token without
`OPENARTIFACT_ALLOWED_HOSTS`), the runner's socket directory missing while Execute Command is on, and every **refused distribution** (an installed extension the core did not load, with its name, version and reason: a missing need, a failing hook, an entry point that does not load, or a service, middleware, error handler or any other contribution of it that cannot be used, which refuses it whole and the application starts without it; [ADR-133](../architecture/adr/133-one-refusal-rule-for-every-slot-and-for-discovery.md)). Every start writes them to the log (`oa logs openartifact | grep "Startup finding"`),
a new one also to the security events (`startup.finding`), and every page shows the unacknowledged ones in a window, **information only**: nothing to open or run, only *Acknowledge*
(one, or all of the findings section; the close button and Escape acknowledge **no** finding: they stay and the window comes back at the next load). The window is the same one that lists the executions the system ended, as a second section with its own heading and colour. An acknowledged finding does not come back at a later start unless its wording changed (it is identified by a fingerprint of its kind and sentence);
one that is gone because you fixed the setting disappears by itself. Findings never contain a value, only names. The window is titled *System findings* because a finding can also arise while the application runs: if a pass of the automatic data cleaning fails (*Settings → Data storage*), the finding *Automatic data cleaning failed* (code `cleaning_failed`, warning) says why (the kind of the error and the first line of its text, no statements or values). The same failure at every pass stays one finding, an open page shows it at once, an acknowledged one stays acknowledged while the sentence is the same, and a later pass that works takes it back (card #294). A part an installed distribution adds to the pages whose template fails while a page is drawn is left out of the pages and is the finding *System finding* (code `part_draw_failed`, warning), once: it names the distribution, the part and the kind of the error, and the part is drawn again only after a restart. They are read at `GET /api/startup-findings` and acknowledged only from the application window.

### The layout file: order and hiding

`OPENARTIFACT_LAYOUT` ([configuration](configuration.md), [ADR-131](../architecture/adr/131-core-distributions-slots-and-discovery.md) addendum 19,
[ADR-132](../architecture/adr/132-the-layout-file-arranges-only-arrangeable-slots.md)) is a YAML or JSON file that you, not an extension, own. It puts
menu entries and other parts first and, in its `hide:` section, takes parts of the user interface away. It reaches only the slots of the user interface
(the *arrangeable* ones: the navigation, the rail of the artifact dialog, the regions of the shell and the page regions; the
[slot reference](../reference/slots.md) marks them):

```yaml
openartifact.nav: [board, pipeline]
hide:
  openartifact.nav: [executions]
  openartifact.settings.tabs: [runtimes]
```

Read once at the start: restart after a change. `openartifact registry` lists the levels (`[hidable]`, `[locked]`), what is hidden and what was not applied.
Only parts their maker marked hidable are hidden; Settings, Credentials, the navigation and header of the shell, the sign-out button, the STOP banner and the system window are locked.
To hide the assistant's user interface, hide its three parts: `openartifact.shell.modules: [assistant]`, `shell.region.panels: [assistant]` and `openartifact.nav: [assistant, div-assistant]`
(its API, the agent tools and the MCP server stay). A key that
cannot be hidden, a misspelt key or slot in `hide`, and an order list or `hide` entry for a slot that is not arrangeable (the middleware, the services,
the start steps, ...) are not applied and show as a finding (*System finding*, `layout_hide_refused`) in the window and in the log; a misspelt key or
slot in an order list is ignored (INFO in the log). For a slot that is not arrangeable the finding reads *The layout file orders `<slot>`, which is not
applied: the slot is not arrangeable; the layout file arranges only the slots of the user interface* (for a `hide` entry: *The layout file hides
`<key>` in `<slot>`, ...*); the order of that slot stays the order of its numbers.
**Hiding changes what is drawn, nothing else**: the page is still served at its address, the API and the permissions are unchanged, so it is no way to forbid
anything. A file that cannot be read is logged and ignored.

## Token rotation and key rotation

The token and the secret key are different secrets with different consequences. See
[Security](security.md) and [Credentials](credentials.md).

**Rotate the token** (leak, a person leaves, periodic):

1. `openssl rand -hex 32`, put the result into `OPENARTIFACT_API_TOKEN` in `deploy/.env`.
2. `oa up -d` (recreates the container with the new environment; a plain restart does not re-read `deploy/.env`).
3. Every browser session ends (a session is bound to the token) and must sign in again; update every
   script, agent and MCP client that sends the old token.

The old environment token stops working at step 2, immediately. **Managed tokens are not touched by this:** a token made
under *Credentials* (`oa_…`, ADR-051) is checked against its own stored hash and survives a new environment token and a new
secret key. After a leak, also revoke the managed tokens under *Credentials* (or `POST /api/credentials/{name}/revoke`).

**Rotate the secret key** (SA-07): it encrypts the stored credentials (through a derived key) and binds the sessions.

1. Put the new key into `OPENARTIFACT_SECRET_KEY` and the old one into `OPENARTIFACT_SECRET_KEYS_PREVIOUS` (comma separated,
   newest first), then `oa up -d`. Every stored credential stays readable; every browser signs in again.
2. `oa exec openartifact openartifact rekey` is refused while the application runs: stop it (`oa stop openartifact`), run
   `oa run --rm --no-deps --entrypoint openartifact openartifact rekey`, start it again. Every value is written again with the
   new key; the command names a value no key opens and leaves it as it is (exit status 1).
3. Remove `OPENARTIFACT_SECRET_KEYS_PREVIOUS` and `oa up -d`.

A backup holds the values encrypted with the key of its time: keep that key with it, or rekey after a restore with the old key
in the ring.

## Everyday commands

| Action | Command |
|--------|---------|
| Start | `oa up -d` |
| Stop (data stays) | `oa down` |
| Status and health | `oa ps` |
| Logs | `oa logs -f` |
| Shell in the container | `oa exec openartifact sh` |
| Delete the data | `oa down -v` (irreversible) |

## The commands of the `openartifact` program

`openartifact` with no command starts the server. A word that is no option is a command of the slot `cli.commands` (ADR-131, addendum 22):
`openartifact help` (also `--help`, `-h`) lists them with one line each. Distribution 0 has `registry [--json]` (what the core loaded, the slots,
the refused distributions and the event catalogue), `rekey`, `backup TARGET`, `restore SOURCE` and `external` (see below and in the sections on
backup and on external agents). An installed distribution may add commands; they are listed and run the same way. A distribution that is
refused (for example because it names a command that is taken) is said on stderr with its reason, and every other command still works. An
unknown word or an option such as `-v` still starts the server, as before.

## Update

Back up first ([below](#backup)). The application only migrates forward on start.

> **Execute Command nodes are off by default** (ADR-075). The node that used to be called *Code* (shell or Python; since
> ADR-113 in a container per job through the `runner` service) now needs `OPENARTIFACT_CODE_NODES_ENABLED=true` in `deploy/.env`. An installation that
> used Code nodes and updates without it keeps its actions, but every such node fails with "Execute Command nodes are
> switched off on this instance" until the variable is set and the container restarted. The stored data does not change. Older migrations
do have a `downgrade()`, but it loses data on purpose (for example Code and HTTP nodes, all stored
credentials, or all but the newest execution per run), so a rollback means restoring the backup made
before the update, together with the older image.

```bash
# from source
git pull && oa up -d --build

# a released image (tags: see CI-CD.md); set OPENARTIFACT_TAG in deploy/.env to pin one
oa pull && oa up -d
```

The entrypoint runs the migrations (`python -m openartifact.migrate`, the same migrations and the same version table as `alembic upgrade head`, which still works by hand; under the lock of the data directory, [below](#one-process-one-volume))
before the server starts and aborts the start when a migration fails: the container exits (and, with `restart: unless-stopped`, is restarted); `oa logs` shows why.
A migration chain of another installed distribution that breaks a rule or fails stops the run with one sentence (*OpenArtifact cannot migrate: …*) and the
container ends with the exit code 2; remove that distribution or install a version that migrates.
Every answer outside `/static/` (pages, API answers, the event stream) is sent with `Cache-Control: no-store`, so a browser keeps none of what the server tells it (ADR-194). The static files are linked as `/static/<build>/...`, where the build is a hash over all served files made at the start: they are cached for ever (`immutable`), and a new build has other URLs, so a browser shows the new build after a reload, not the old one from its cache. The plain `/static/...` URL still works and revalidates with its ETag. With `OPENARTIFACT_DEBUG` the versioned URL revalidates too, for files you edit while the server runs. A page also names the modules it imports (`<link rel="modulepreload">`, read from the `import` lines of the files once at the start), so a first visit fetches them as one set instead of level by level; this matters most the longer a request takes to reach the application.
After the update check `oa ps` (healthy), `curl http://localhost:2909/health` (the answer carries the
version) and the start of the log (below).

## After a restart: executions the system ended

A restart (an update, a crash, a killed container) ends every run that was still running as *stopped* with the note *Interrupted by restart*
([execution history](execution-history.md#executions-the-system-ended)). Nobody stopped them, so the web interface tells you: the next page you open shows an
overlay with the executions that were interrupted, and you accept them (*Acknowledge*) or run them again (*Rerun*, with the published version). If the start also found problems, the same window shows them as a second section (*System findings*), tinted differently; closing the window acknowledges the interrupted executions and never the start findings. The same list is
`GET /api/v1/executions?end_cause=any&acknowledged=false` and the MCP tool `list_uncontrolled_executions`; `POST /api/v1/executions/acknowledge` marks them as seen.
Executions that earlier restarts interrupted (before the overlay existed) are marked as seen by the migration, so they do not come up.

## Stopping all execution (STOP)

When a run, an agent or a script goes wrong, the **emergency stop** ([execution history](execution-history.md#the-emergency-stop)) aborts every
running execution and refuses every start until it is switched off; the state is kept in the database, so a restart of the container keeps
it. It is a personal setting (*Settings > Personal > Show the emergency stop*, off by default) and can be set from the browser, with
`PUT /api/v1/settings/stop` (`{"active": true}`) or through MCP; whoever holds a token can switch it, like any other write. Switching it **on**
needs the setting, switching it **off** never does. To stop in the middle of the night from outside: `curl -X PUT -H "Authorization: Bearer
$TOKEN" -H "Content-Type: application/json" -d '{"active": true}' http://127.0.0.1:2909/api/v1/settings/stop`.

## Limiting parallel executions

Executions run side by side. Two limits apply: the operator's `OPENARTIFACT_MAX_CONCURRENT_RUNS` (default 8; a start above it is queued), and the **personal limit** (*Settings > Personal > General > Limit parallel executions*, off by default, 1 to 999; `PUT /api/v1/settings/personal` with `max_parallel_executions`, `null` switches it off). While as many executions run as the personal limit says, a real start (browser, API, MCP, assistant, answer, rerun) is **queued** (`202`, state `queued`, note *Queued: position N*) and begins by itself, first in first out, when an execution ends, when a limit is raised, after a restart (the queue survives it) and at the latest 30 seconds later; a dry run always starts at once, is never queued, and counts as running while it runs; a pipeline that calls other pipelines is one execution; the time in the queue does not count for the time limit of the run ([ADR-129](../architecture/adr/129-execution-queue.md), [ADR-100](../architecture/adr/100-limit-of-parallel-executions.md)). Stop the card to cancel a waiting start; the emergency stop ends all of them. The limit is for the whole instance and is read again when the container starts. A **weighted quota** (*Settings > Personal > General*, `execution_quota` and `quota_weight_claude_code`, `quota_weight_opencode`, `quota_weight_internal`, off by default) is checked before every action with an agent: what does not fit waits, strictly first in first out (a start before its first action is `queued`, a run in the middle of its pipeline is `waiting` and holds no job); actions without an agent and dry runs are never held back ([ADR-128](../architecture/adr/128-weighted-quota-of-executions.md)). It applies **in addition** to `OPENARTIFACT_MAX_CONCURRENT_RUNS` and to the personal limit above: the strictest limit wins, so with a quota larger than what the operator's cap allows, the cap is what holds. The runner's own `max_parallel` (default 4) still limits the external agents running at once on the host. Check these three together before switching the quota on.

## Health, logs and log levels

`GET /health` is open (no token, no `Host` check) and answers `200` while the process serves requests;
the compose health check calls it every 30 s (3 retries, 30 s start period). It does not test the
database beyond the process being up: a failed migration shows as a container that exits, not as
`unhealthy`.

`OPENARTIFACT_LOG_LEVEL` sets the level (`DEBUG`, `INFO`, `WARNING`, `ERROR`). `INFO` logs the start
(version, environment, data directory), warnings for an open instance (no token) or the default secret
key, and, after a hard stop, `Cleaned up N leftover code process(es)`. `DEBUG` is verbose; use it for a
short investigation. The configured token and key and the values of credentials a node is using are masked
in log lines; do not rely on that for anything you paste into a ticket without reading it.

```bash
oa logs -f --tail 100
```

## Security events and incident response

Every security-relevant event is written twice (security remediation WP-06): as a row the operator reads at
`GET /api/security-events` (newest first, `limit` up to 500, `before=<at>` pages back) and as one JSON line on the logger
`openartifact.security` (`oa logs openartifact | grep security_event`). Recorded: sign-ins and failed sign-ins (token and SSO,
with the client address uvicorn trusts), sign-outs, refused bearer tokens, every change and refused change of a credential,
secrets, LLM providers, run limits, retention, storage cleaning, the emergency stop, ended sessions, the findings of a start (`startup.finding`), and every run of code
(runtime, language, network and workspace grants, how many secrets, how it ended). Never a value, a token, a hash, code or
output. Events are kept `OPENARTIFACT_SECURITY_EVENTS_KEEP_DAYS` (365) days; refusals are stored at most 30 a minute (the log
line is written every time), so a flood of wrong tokens cannot fill the disk.

**Counting refused sign-ins (for a proxy or an alarm):** `GET /api/security-events/refusals` (the operator's token) answers with
how many sign-ins were turned away since the application started: `total`, `by_action` (`auth.refused`: a wrong or unknown bearer
token, or a session cookie the server does not know, expired or ended; `login.token`: a wrong token at the sign-in page;
`login.sso`: a refused or failed single sign-on), `last_at` and `since`. Every refusal is counted, also those the table does not
store in a flood. The count is in memory and starts at zero with the application. Poll it and alarm on the rise, or count the
`auth.refused`, `login.token` and `login.sso` lines of `openartifact.security`; the application itself does not block anyone
(that is the proxy's job).
The assistant's events (`assistant.*`: the start of a session, the confirmation, refused tool calls with their reason, successful write calls; each with `session_id`, `channel` and `requester` in `detail`) are described in [The assistant and prompt injection](../security/assistant.md#where-to-find-what-the-assistant-did).

**Which copy to trust:** the table is part of the database, and whatever can write the database can change it: the application
itself, and code of the unsandboxed runtime. Code in the sandbox cannot reach it. Ship the log lines to a collector outside the
container (a log driver, a forwarder) when you need a trail that survives a compromised application.

**After a suspected leak:** look up the refused tokens and the changes by `token:<name>` in the events; revoke managed tokens
under *Credentials*; end sessions with `DELETE /api/sessions` (every one but your own); rotate the environment token (ends every
session); check `credential.*` and `secret.*` events for changes you did not make.

## Backup

`openartifact backup` copies the database with SQLite's backup API (consistent while the application runs, also during
writes) and checks the copy with `PRAGMA integrity_check`. With `-` it writes to stdout, so no copy is left on the data volume:

```bash
oa exec -T openartifact openartifact backup - > ./openartifact-$(date +%F).db
```

(`-T`: no terminal, the bytes go through unchanged.) Natively: `openartifact backup /path/to/new-file.db`; it refuses to
overwrite a file. Treat the file like the data it holds: **it contains the stored credentials, encrypted, and the executions'
step outputs in clear text**. `deploy/.env` (token, secret key) is not part of it: store it separately, **but keep the
`OPENARTIFACT_SECRET_KEY` that belongs to the backup**: without that key (or a key ring that contains it) the credentials in the
file are unreadable. Encrypting the file at rest is the job of the backup tool that stores it. Schedule it with cron or a
systemd timer on the host. `tests/test_maintenance.py` takes a backup while another connection writes, restores it into a
fresh directory, reads a credential with the same key and starts the application on it.

## Restore

`openartifact restore FILE` replaces the database with a backup while the application is stopped (it refuses while the data
directory is in use). The file must pass the integrity check, hold an OpenArtifact schema and be at a revision this version
knows: a backup of a newer version is refused, an older one is migrated forward at the next start. Changes since the backup
are lost.

```bash
oa down                                                     # stops the application, the volume stays
oa run --rm --no-deps -v "$PWD":/backup:ro --entrypoint openartifact openartifact restore /backup/openartifact-2026-11-22.db
oa up -d && oa ps
```

The restore removes the old `-wal` and `-shm` files (they belong to the replaced database) and puts the backup in place in one
rename. To restore into a fresh installation, use the same `OPENARTIFACT_SECRET_KEY` as the one that wrote the backup.

## The volume

The data lives in the named volume `openartifact-data`; compose prefixes it with the project name, so under
the default project name (the folder `deploy`) it is `deploy_openartifact-data`. `docker volume inspect
deploy_openartifact-data` shows where it is on the host. Always use the compose commands above instead
of mounting the volume by hand: the name differs with the project name.

## The container

The container runs as an unprivileged user (UID 1000) on a read-only root file system; only `/data` and a
sized tmpfs `/tmp` (`noexec`) are writable; an init is PID 1. All Linux capabilities are dropped, `no-new-privileges` is set, and the container
is limited to 256 processes and 1 GiB of memory. The published address is `127.0.0.1` unless you change
`OPENARTIFACT_BIND`. These flags are the reference hardening; if you start the image with `docker run`,
pass the same ones (see [deploy/README.md](../../deploy/README.md)). Raise a limit only with a reason.

### Execute Command nodes in the container

Execute Command nodes do **not** run in this container ([ADR-113](../architecture/adr/113-execution-runtime-with-a-container-per-job.md)). With the default runtime
(`OPENARTIFACT_CODE_RUNTIME=sandbox`) the application hands each job to the `runner` service ([deploy/README.md](../../deploy/README.md#the-runner-execute-command-adr-113)),
which starts a container of its own per job from the same image: no `/data`, no network unless granted, a random user, its
own `/job` tmpfs, an init as PID 1, removed when the job ends, times out or its run is stopped. Without a reachable runner
the node fails (`oa ps` shows whether `runner` is healthy; `oa logs runner` names each job, never its secrets). The limits
interact:

- The `OPENARTIFACT_CODE_*` limits are the cgroup and ulimit limits of **one job's** container (memory 512 MiB without swap,
  64 processes, 1 CPU, 64 MiB per file, 256 files, the node's timeout); the runner lowers each to its own ceiling
  (`OPENARTIFACT_RUNNER_*_MAX*`) and runs at most `OPENARTIFACT_RUNNER_MAX_PARALLEL` (4) jobs at a time; a further one waits
  up to its timeout for a place.
- The jobs' memory is not part of the application's `mem_limit`: size the host for the application plus
  `MAX_PARALLEL × CODE_MEMORY_LIMIT_MB`; an agent job (an external coding agent) gets 2048 MiB at least, so count `MAX_PARALLEL × 2048`
  when agents run ([ADR-138](../architecture/adr/138-an-agent-job-gets-2048-mib-of-memory.md)).
- Runtimes that reserve a lot of address space (Java, Node.js, Go) are not in the image.

Safety switches, from strongest to weakest: `OPENARTIFACT_CODE_NODES_ENABLED` unset or `false`, the default (no Execute Command
node runs); no token (open mode refuses Execute Command nodes unless `OPENARTIFACT_CODE_NODES_WITHOUT_TOKEN=true`, for local
development only); no network for jobs (`OPENARTIFACT_CODE_NETWORK_ALLOWED`, `OPENARTIFACT_RUNNER_NETWORK`); no workspaces
(`OPENARTIFACT_RUNNER_WORKSPACES`). `OPENARTIFACT_CODE_RUNTIME=unsandboxed` runs the code as a child of the application with
its rights (database, network, processes): development only, the start warns.

## Database size and history retention

Every start of an artifact is an execution that stores a frozen snapshot of the graphs it ran (JSON), every step with its
output (up to 256 KiB each, 1 MiB per execution), the details of agent steps and the run context. By default the 50 newest
executions per artifact are kept (`OPENARTIFACT_EXECUTION_HISTORY_DEFAULT_KEEP`; `0` keeps everything and lets the file grow
with every run); the retention rules (*Executions → Retention*) decide the rest ([Execution history](execution-history.md)).

**Notifications.** A short hint at the bottom right of every page, for example "Execution #55 failed" when an execution of a card ends (done: green, failed: red,
stopped: yellow; each with its own symbol), tells the user something while they work elsewhere. A click on the box opens the Executions page. It stays for a while and fades;
the pointer or the keyboard on it holds it, Escape or the cross closes it. It is only temporary ([ADR-143](../architecture/adr/143-notifications-are-temporary-events-the-page-shows-for-a-while.md)):
nothing is stored, a page that is not open does not get it, a reload shows none, and where the details are is where they always were (the log of the execution, the history of the card).
A dry run and a hidden card send none. *Settings → Personal → General → Notifications* sets how long each type stays (success and information 5 s, warning and error 8 s; 2 to 60 seconds,
each with *Reset to default*) and how many stand stacked at once (4; 1 to 10; the others are counted as "+N more" and appear as places become free); a change applies to the open pages
without a reload. A script or an agent sends one with `POST /api/v1/notifications` or the MCP tool `send_notification` (type, a text of at most 200 characters, optionally a link that is a path of the application).

**The limits are the user's.** *Settings → Personal* has the tabs *General*, *Data storage*, *Execution* (the two run limits of one execution with their own Save, and the operator's number of runs at the same time, read-only) for the operator *Runtimes* (ADR-084, addenda 1 and 2; ADR-039, addendum) and *Assistant* (provider, model, tools, write permission and the limits of the assistant's sessions, with its own Save; ADR-125, addendum). The *Data
storage* tab shows the seven limits on the left and the database on the right. **Nothing changes until the user changes a field:** a field nobody set shows its default (the operator's value above
for the executions kept per artifact, 256 KiB and 1024 KiB for the longest stored output of a step and of an execution) and is stored as *not set*;
step outputs and details emptied after N days, a size limit for the data of all executions (MiB), the background cleaner (every N hours) and a warning
size for the file are **switches, off by default**. The database column shows the size of the database file and its write-ahead log, the free pages,
the biggest tables, the data of all executions, whether the cleaner is on and when it runs next, and the last pass, with *Preview*, *Clean now* and
*Shrink database* at its bottom (what each does is its tooltip). A count of executions that is emptied returns to its default; `0` is stored only when typed, and the field then says it keeps every execution.

- **Preview** shows what a pass would delete or empty, per kind, in entries and bytes; nothing changes. **Clean now** asks first and
  does exactly that, then truncates the write-ahead log. The background cleaner does the same when its interval has passed. A pass
  deletes only what the user's limits and retention rules hit; **cards, comments and their history are never deleted**, nor a running
  execution. Emptied steps keep their row and result and say `data_pruned`.
- **Visible data** (what the interface, API or MCP shows: executions, steps, credentials' history, ...) is removed only by those limits and
  rules; the only **technical** data that grows is the write-ahead log and free pages, which every pass deals with. The full list is in
  [ADR-084](../architecture/adr/084-data-storage.md).
- **Shrink database** (`VACUUM`) rewrites the file so unused space goes back to the disk. It needs about as much free disk space as the
  file and its log take, holds the database for a moment, and is refused when the disk has less. Take a [backup](#backup) first.
- `GET`/`POST /api/settings/storage[/preview|/clean|/shrink]` (also under `/api/v1`) and two read-only MCP tools (`get_storage_status`,
  `preview_storage_cleanup`) show the numbers; nothing over MCP deletes.
  The status (`GET /api/settings/storage`) is a scan of the database, so the server keeps its answer for 30 seconds and runs one scan for all who
  ask at once; a cleaning pass started by hand, a shrink, deleting executions or a card by hand and a saved storage or run-limits setting drop it at
  once. The automatic retention cleanup that the engine runs after a run does not: it may leave the shown storage figures up to the 30 seconds
  old. The Personal settings page asks for it only when its Storage tab is shown. The Runtimes status keeps the reading of the tools volume the same way
  (an agent job); an install or a rollback made in the server drops it, and whether an order is running is read live on every call. An install made
  with the CLI command `openartifact external install` runs in another process and cannot drop it, so the server may show the old status for up to 30 seconds.

The database runs with `auto_vacuum = FULL`: deleting rows (an execution, its artifact, retention) returns the freed
pages to the file system when the change is committed, so the file shrinks again (after the next WAL checkpoint,
which the application does regularly and on shutdown). A new database is created in this mode. A database from an
earlier version is converted **once** at the next start: the start-up migration step runs a single `VACUUM`, which
rewrites the file, needs free space about the size of the database during the run and holds the file for that time
(seconds for a small one). Take a [backup](#backup) before the first start of a new version if the database is large.

The setting is a property of the file: a restore of an old backup that was not converted is converted again at the
next start. Deleting rows costs a little more CPU than before because the file is truncated; with a history of
normal size this is not noticeable.

## One process, one volume

The application keeps its live-update bus, its run engine and its guards in memory of one process. Run
exactly one container per volume. Starting a second one against the same volume breaks SSE fan-out and the
run limits and risks write conflicts.

The application enforces this with an exclusive lock on `openartifact.lock` in the data directory (`/data` in the
container), taken at start before anything else and held until it ends. A second process on the same data directory does
not start. Started by hand (`openartifact`), its log ends with (the message is one line) and it exits with status 3:

```
openartifact.exceptions.ConfigurationError: The data directory /data is in use by another OpenArtifact process
(it holds the lock on /data/openartifact.lock). Only one process may use a data directory: stop the other process
or container first.
ERROR:    Application startup failed. Exiting.
```

The running instance is not affected. With `restart: unless-stopped` Docker restarts the refused container
and it is refused again until the first one ends. `oa up -d` stops the old container before it starts the new
one, so an update or a recreate is not refused. The lock ends with the process however it ends (a kill or an
OOM kill included); the file stays in the volume, is empty and needs no cleanup — do not delete it while the
application runs.

A second container is refused one step earlier: the entrypoint's migrations (`python -m openartifact.migrate`) hold the same
lock (`python -m openartifact.process_lock`), so it never migrates the database the first one serves. Its log ends with
"ERROR: The data directory /data is in use by another OpenArtifact process …" and "Aborting startup.", and it exits
with status 3. One limit: on a file system without lock support the application
logs "cannot be locked ... starting without the lock" and starts without the protection.
