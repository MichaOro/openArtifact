# 7. Deployment View

## 7.1 Runtime-Environment Overview

```
┌─────────────────────────────────────────────────────────────────────┐
│ Docker host (Linux)                                                 │
│                                                                     │
│   optional TLS reverse proxy (nginx, Caddy) ── 443                  │
│        │                                                            │
│        ▼  127.0.0.1:2909  (OPENARTIFACT_BIND : PUBLISHED_PORT)      │
│  ┌───────────────────────────────────────────────────────────────┐  │
│  │ openartifact container (UID 1000, read-only root fs,          │  │
│  │   cap_drop ALL, no-new-privileges, pids 256, memory limit)    │  │
│  │                                                               │  │
│  │   docker-entrypoint.sh: openartifact.migrate (under the lock) │  │
│  │   → openartifact (uvicorn, one process, port 2909)            │  │
│  │        │  jobs (Execute Command, Code, agents) go over        │  │
│  │        │  the socket on the volume runner-socket              │  │
│  │        ▼                                                      │  │
│  │   outbound: HTTP nodes (checked addresses), providers, GitHub │  │
│  │                                                               │  │
│  │   writable: /data (volume) and /tmp (tmpfs, in RAM)           │  │
│  └──────────────┬─────────────────────────────┬──────────────────┘  │
│                 │                             ▼                     │
│                 │  runner container (no network, Docker socket)     │
│                 │     └─► one job container per job (own limits)    │
│                 ▼                                                   │
│  volume openartifact-data → /data: openartifact.db (+ -wal, -shm),  │
│                             openartifact.lock                       │
└─────────────────────────────────────────────────────────────────────┘
```

One container per volume: the application keeps the event bus, the run engine and the caps in memory of one
process (chapter 11). The application holds an exclusive lock on `/data/openartifact.lock` while it runs; a second
container or process on the same volume exits at start with "The data directory /data is in use by another
OpenArtifact process" (ADR-094). Execute Command and Code nodes do not run in this container: the compose service `runner` starts a container per job (ADR-113, [7.4](#74-resource-limits-and-execute-command-nodes-in-the-container)); the compose file also has the service `agent-image` that pulls the image of external coding agents and ends at once (ADR-116, [8.5](08-cross-cutting-concepts/08.05-execution-nodes-safety.md)).

## 7.2 Development Environment

- Local Python 3.12+ with `uv` or `pip` (CI uses pip); SQLite, a local file, no server
- The default data directory `/data` is usually not writable on a workstation: set `OPENARTIFACT_DATA_DIR=./.data`
  (for example in `.env` at the repository root), run `alembic upgrade head`, then `openartifact`
- `docker compose -f deploy/docker-compose.yml up --build` for integration testing

The commands are in the [README](../../../README.md#development) and the [testing guide](../../guides/testing.md).

## 7.3 Deployment Environment

The deployment is defined by files, not copied here, so that it cannot drift:

| What | File |
|------|------|
| Service, volume, hardening, health check, port mapping | [`deploy/docker-compose.yml`](../../../deploy/docker-compose.yml) |
| Settings (copy to `deploy/.env`, required) | [`deploy/.env.example`](../../../deploy/.env.example) |
| Image build (multi-stage, `python:3.12-slim`, non-root user) | [`Dockerfile`](../../../Dockerfile) and the allow-list [`.dockerignore`](../../../.dockerignore) |
| Start: migrations, then the server | [`scripts/docker-entrypoint.sh`](../../../scripts/docker-entrypoint.sh) |

| Aspect | Configuration |
|--------|---------------|
| Image | built from source (`build:`) or `ghcr.io/michaoro/openartifact:${OPENARTIFACT_TAG:-latest}` ([CI/CD guide](../../guides/CI-CD.md)) |
| Runtime user | `openartifact` (UID 1000, non-root); `/app` and the installed package belong to root |
| Container hardening | `read_only: true`, tmpfs `/tmp`, `cap_drop: ALL`, `no-new-privileges`, `pids_limit: 256`, `mem_limit` (see below) |
| Port | the application listens on `OPENARTIFACT_PORT` (2909); published as `OPENARTIFACT_BIND:OPENARTIFACT_PUBLISHED_PORT` (default `127.0.0.1:2909`, local only) |
| Volume | `openartifact-data` at `/data`, the only persistent state (named `deploy_openartifact-data` under the default compose project name) |
| Health check | `GET /health` through Python's `urllib` (no `curl` in the image), every 30 s, 30 s start period |
| Restart | `restart: unless-stopped` |
| Configuration | `deploy/.env` (all `OPENARTIFACT_*` settings, [reference](../../guides/configuration.md)) |
| TLS | not in the application; a reverse proxy ([guide](../../guides/reverse-proxy.md)) |
| HTTP/2, compression | not in the application either: the proxy speaks HTTP/2 or HTTP/3 and compresses text answers except `text/event-stream`; the guide has the settings and the measurement ([ADR-011](../adr/011-board-interactions-sse-and-pointer-dnd.md)) |

The commands for start, update, health, backup and restore are in the [operations guide](../../guides/operations.md):
`docker compose -f deploy/docker-compose.yml ps` shows the health state, an update from source is
`git pull && docker compose -f deploy/docker-compose.yml up -d --build`, and a backup uses SQLite's backup API (the
database runs in WAL mode, so copying the file is not safe). `docker compose down` keeps the volume; `down -v` deletes it.

### 7.4 Resource limits and Execute Command nodes in the container

| Limit | Where | Effect |
|-------|-------|--------|
| `mem_limit` (1g in the compose file) | container (cgroup) | The kernel kills the container's biggest process when the total is exceeded. Counts everything: the application (roughly 150 to 250 MB), and the files in the tmpfs `/tmp`; in the `unsandboxed` runtime also the Execute Command processes |
| `pids_limit: 256` | container | All processes and threads of the container, the application's threads included |
| `OPENARTIFACT_CODE_MEMORY_LIMIT_MB` (default 512) | per job | the memory limit of the job's container (cgroup, no swap; a profile may raise the floor, the runner caps it with `OPENARTIFACT_RUNNER_MEMORY_MAX_MB`); in the `unsandboxed` runtime `RLIMIT_AS`, an address-space limit that is not a guarantee of the real memory used |
| `OPENARTIFACT_CODE_PROCESS_LIMIT` (default 64) | Execute Command nodes | the processes of the job's container (the runner caps it with its own maximum; a Code node gets at most 16); in the `unsandboxed` runtime `RLIMIT_NPROC`: the user's current count plus this number |
| other `OPENARTIFACT_CODE_*` limits | per job | file size, open files, output size, CPUs (`OPENARTIFACT_CODE_CPU_LIMIT`); CPU time follows the node's timeout |

Execute Command nodes do not run in the application's container ([ADR-023](../adr/023-safety-model-of-execution-nodes.md), [ADR-113](../adr/113-execution-runtime-with-a-container-per-job.md)): the compose service `runner` (the
Docker socket, no network, no capabilities, read-only, none of `deploy/.env`) starts a container per job from the same image,
with no volume of the application, no network unless granted, a random user, cgroup limits of its own and an init as PID 1,
and removes it when the job ends ([deploy/README.md](../../../deploy/README.md#the-runner-execute-command-adr-113)). The
application reaches the runner through a socket on the volume `runner-socket` (read-only for the application). The
application's container itself has an init as PID 1 and a sized `/tmp` ([8.5](08-cross-cutting-concepts/08.05-execution-nodes-safety.md)).
In the `unsandboxed` runtime (development only) the code runs in the application's container as before
([6.7](06-runtime-view/06.07-code-node-execution.md)).
Agent jobs (external coding agents, [ADR-116](../adr/116-external-coding-agents-through-the-runner.md)) join the network `agents`; with the optional compose profile `egress` they join an internal network
without an address of the host instead, and the service `egress-proxy` (Squid, a list of allowed hosts) is their only way out ([deploy/README.md](../../../deploy/README.md#the-egress-proxy-optional)).
Settings reference: [configuration guide](../../guides/configuration.md).

### 7.5 Data, backup and the secret key

All state is in `/data/openartifact.db`: artifacts, pipelines, runs, the execution history (including the frozen
snapshots and step outputs, so the file grows with use, see the retention setting) and the stored credentials
(encrypted). Back up with SQLite's backup API as shown in the header of
[`deploy/docker-compose.yml`](../../../deploy/docker-compose.yml) and in the [operations guide](../../guides/operations.md#backup);
copying the live file in WAL mode is not safe. Credentials in the backup are readable only with the same
`OPENARTIFACT_SECRET_KEY`: keep the key with the backup (in a different place than the database file), because without
it every stored credential is lost; a key is rotated with `OPENARTIFACT_SECRET_KEYS_PREVIOUS` and `openartifact rekey`
([8.6](08-cross-cutting-concepts/08.06-credential-store.md)). `openartifact backup -` and `openartifact restore FILE` are the
commands ([operations guide](../../guides/operations.md#backup)). Nothing schedules backups.
