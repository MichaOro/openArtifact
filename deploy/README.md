# deploy

Docker Compose deployment: one container, SQLite in a named volume.

- `docker-compose.yml` — the service, its hardening (see below), the volume and the health check
- `.env.example` — every setting with a comment; copy it to `deploy/.env` (required, next to the compose file; never commit it)

The `Dockerfile` and `.dockerignore` are at the repository root (the build context), and `scripts/docker-entrypoint.sh`
(migrations, then `exec openartifact`) is copied into the image. There is no PostgreSQL variant: openArtifact's own data stays
in SQLite for good (ADR-020). PostgreSQL may later appear as a *data source* behind a connector layer, not as the application's
database.

Run every command from the repository root:

```bash
cp deploy/.env.example deploy/.env       # then set the token and the secret key
docker compose -f deploy/docker-compose.yml up -d --build
docker compose -f deploy/docker-compose.yml ps
```

## Access protection

Set `OPENARTIFACT_API_TOKEN` (at least 32 characters, `openssl rand -hex 32`) and a secret key of your own in `deploy/.env`.
With a token the whole application asks for it: browsers get a sign-in page, scripts and agents send
`Authorization: Bearer <token>` (also for `/api/v1` and `/mcp`). Without a token the application is open, `/api/v1` and
`/mcp` are closed, and Execute Command nodes and credentials are unavailable. **The container listens on `0.0.0.0`, so it does not start
without a token**: it stops with a message that names the two ways out, `OPENARTIFACT_API_TOKEN` or, for open access on a network you
trust, `OPENARTIFACT_ALLOW_OPEN_NETWORK=true` (the start then logs a warning). A copy of `deploy/.env.example` with an empty token
therefore fails at once until one of the two is set. The application refuses to start with a short token, or with a token
and a secret key that is missing, the default or shorter than 32 characters. Do not change the secret key later: it encrypts the stored
credentials, which become unreadable. See [Security](../docs/guides/security.md), [Credentials](../docs/guides/credentials.md),
ADR-016, ADR-017, [SECURITY.md](../SECURITY.md) and the [guide](../docs/guides/integration.md).

## Published address

The container is published on `127.0.0.1:2909` (`OPENARTIFACT_BIND`, `OPENARTIFACT_PUBLISHED_PORT`). `OPENARTIFACT_PORT` is the
port inside the container (inside it the application listens on `0.0.0.0`, which the image sets itself, so the published port arrives); the mapping and the health check follow it. `0.0.0.0` opens the network: set a token and put a TLS
proxy in front ([reverse proxy guide](../docs/guides/reverse-proxy.md)).

## Compose variables

Read by the compose file (from `deploy/.env` or the shell), not by the application:

| Variable | Default | Meaning |
|----------|---------|---------|
| `OPENARTIFACT_BIND` | `127.0.0.1` | Host address the port is published on; from another machine use an SSH port forward (`ssh -L 2909:127.0.0.1:2909 host`) or a proxy |
| `OPENARTIFACT_PUBLISHED_PORT` | `2909` | Host port |
| `OPENARTIFACT_TAG` | `latest` | Image tag when you pull a released image. `latest` moves with every release: for a deployment set a fixed version (for example `0.1.0`) and change it when you update. Released images are signed, see [CI/CD and releases](../docs/guides/CI-CD.md#scan-and-signature-of-the-image) |

Everything else in `deploy/.env` is an `OPENARTIFACT_*` application setting ([configuration reference](../docs/guides/configuration.md)).

## Hardening in the compose file

| Setting | Effect |
|---------|--------|
| `read_only: true` and `tmpfs: /tmp:size=256m,noexec` | the root file system is read-only; only the volume `/data` and a sized, memory-backed `/tmp` are writable |
| `init: true` | a small init is PID 1: it reaps every process that ends and hands on `SIGTERM` |
| `cap_drop: ALL` | no Linux capabilities |
| `security_opt: no-new-privileges` | a process cannot gain privileges |
| `pids_limit: 256` | at most 256 processes and threads in the container |
| `mem_limit: 1g` | memory limit of the container (`/tmp` counts against it) |
| user `1000` (Dockerfile) | the application runs unprivileged; `/data` is `0700` |
| published on `127.0.0.1` | not reachable from the network unless `OPENARTIFACT_BIND` says so |

## The runner (Execute Command, ADR-113)

Execute Command nodes do not run in the application's container. The service `runner` starts **one container per job**
from the same image: no network (unless the operator offers one with `OPENARTIFACT_RUNNER_NETWORK` *and* allows it with
`OPENARTIFACT_CODE_NETWORK_ALLOWED`), no volume of the application, a random user, its own memory, process and CPU limits, an
init as PID 1, no Docker log; the job's secrets and context come on its stdin. The container is removed when the job ends,
times out or its run is stopped; a runner that starts removes what an earlier one left.

| Setting of `runner` | Why |
|---------|--------|
| the Docker socket | the one component that starts containers; whoever controls it controls the host |
| `network_mode: none` | it needs no network: the application reaches it through the socket volume |
| `read_only`, `cap_drop: ALL`, `no-new-privileges`, `init`, `pids_limit`, `mem_limit` | it gets nothing it does not need |
| `user: "0:1000"` | root only to open the Docker socket (it belongs to root), group 1000 so that its socket is the application's |
| `environment:` (no `env_file`) | it never sees the token, the secret key or any other line of `deploy/.env` |
| volume `runner-socket` | read-write for the runner, read-only for the application |

Workspaces are host directories a job sees under `/workspace`, named by the operator only
(`OPENARTIFACT_RUNNER_WORKSPACES=repo=/srv/git/repo:ro;site=/srv/site:rw:uid=1000`); a node names one, never a path. A second
OpenArtifact on the same Docker host needs its own `OPENARTIFACT_RUNNER_SCOPE`. Rootless Docker: set
`OPENARTIFACT_DOCKER_SOCKET`. CI runs this compose file as shipped (`tools/smoke_compose.sh`).

## External coding agents (ADR-116)

A coding-agent CLI (Claude Code, OpenCode) runs in a job of the runner too, never on the host and never in the application's container.
Compose brings everything it needs; the user wires nothing:

| Part | What it is |
|------|------------|
| service `agent-image` | pulls the **agent image** (the same pinned Python base plus git, `gpgv` and CA certificates; no Node; about 317 MB, 79 MB compressed) and **ends at once** (`entrypoint: ["true"]`, `restart: "no"`): `docker compose up` shows it as `Exited (0)`, which is not a failure. The runner pulls nothing, so this service is how the image arrives |
| volume `agent-tools` | the CLIs, installed by an install job (a fixed version; Claude Code: SHA256 and the release signature checked; OpenCode: the SHA256 of its archive, pinned in the installer, since its releases carry no signature). Mounted **read-only** in agent jobs, **read-write** in the install job only. Named by `OPENARTIFACT_AGENT_TOOLS_VOLUME` (default `openartifact-agent-tools`) |
| volume `relay-socket` | the socket of the application's **relay** for the model calls of coding agents ([ADR-184](../docs/architecture/adr/184-a-provider-maintained-in-the-application-serves-external-agents-through-a-relay.md)): the application makes the socket in this volume (**read-write**, at `/run/openartifact-relay`; the compose file sets `OPENARTIFACT_RELAY_SOCKET=/run/openartifact-relay/relay.sock`, which **switches the relay on**: an external agent can then use a provider that is maintained in the application, and its key stays there; a `docker-compose.override.yml` that sets the variable of the service `openartifact` to an empty text switches it off, and a run with such a provider is then refused with a sentence that says so), and the runner shows the volume **read-only**, at `/relay`, to the agent jobs whose request asks for the relay, and to no other job. A job reaches a socket through a read-only mount (the application reaches the runner's socket the same way). No host path, no port and no network rule is involved. Named by `OPENARTIFACT_RELAY_VOLUME` (default `openartifact-relay-socket`); a second OpenArtifact on the same Docker host needs its own name |
| network `agents` | the one network agent jobs may join, with `com.docker.network.bridge.enable_icc: "false"`: two jobs cannot reach each other by address. Named by `OPENARTIFACT_AGENT_NETWORK` (default `openartifact-agents`). It needs a free address pool: on a host that already has many Docker networks the creation can fail. Its bridge has the name Docker gives it (`br-` and the network's id); a fixed one for rules of the host is an opt-in, see below |
| `runner` settings | `OPENARTIFACT_RUNNER_AGENT_IMAGE`, `_TOOLS_VOLUME`, `_RELAY_VOLUME`, `_AGENT_NETWORK` point at those (a runner without `_RELAY_VOLUME` refuses a job that asks for the relay, with the reason); `OPENARTIFACT_RUNNER_AGENT_TIMEOUT_MAX_SECONDS` (default 1800) is the hard time limit of an agent job; an agent job gets **2048 MiB** of memory at least (OpenCode was measured at up to 1.4 GiB, see [ADR-138](../docs/architecture/adr/138-an-agent-job-gets-2048-mib-of-memory.md)), a higher `OPENARTIFACT_CODE_MEMORY_LIMIT_MB` wins up to the ceiling `OPENARTIFACT_RUNNER_MEMORY_MAX_MB` (default 2048) |

The ceiling `OPENARTIFACT_RUNNER_MEMORY_MAX_MB` cuts what an agent job gets, so set it to 2048 or more; the runner warns at its start when it is lower. With the default `OPENARTIFACT_RUNNER_MAX_PARALLEL=4`, four agent jobs at the same time need 8 GiB of memory on the host (4 x 2048 MiB), more when you raise `OPENARTIFACT_CODE_MEMORY_LIMIT_MB`.

A job gets the agent network only when its request asks **and** the operator allows it with
`OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED=true` in `deploy/.env` (a switch of its own: `OPENARTIFACT_CODE_NETWORK_ALLOWED`
does not open it) **and** the runner offers the network. The model server and the CLI's download need it.

The CLI can be installed, updated and rolled back in the browser: **Settings, Personal, Runtimes** (the operator only; it installs the version pinned by
`OPENARTIFACT_EXTERNAL_CLAUDE_CODE_VERSION` / `..._OPENCODE_VERSION`, and says why it cannot when the switch above is off or the runner is not reachable).
An agent then picks its runtime in the agent editor. The commands below do the same without the UI:

Commands for the operator, inside the application container:

```bash
docker compose -f deploy/docker-compose.yml build                     # builds the application and the agent image
docker compose -f deploy/docker-compose.yml up -d
docker compose -f deploy/docker-compose.yml exec openartifact openartifact external status
docker compose -f deploy/docker-compose.yml exec openartifact openartifact external install claude-code
docker compose -f deploy/docker-compose.yml exec openartifact openartifact external ping claude-code --secret MODEL_KEY
docker compose -f deploy/docker-compose.yml exec openartifact openartifact external install opencode
docker compose -f deploy/docker-compose.yml exec openartifact openartifact external ping opencode          # a free model, no key
```

`docker compose down -v` also removes the volume `agent-tools` (install again in Settings, Personal, Runtimes, or with `external install`).

`MODEL_KEY` is the NAME of a credential stored under Credentials (an Anthropic API key, or the key of a gateway with
`--base-url`); it is read by name and never typed on the command line.

**OpenCode** installs only a version the installer has pinned (today `1.19.6`). `external ping opencode` uses a **free model of
OpenCode's own service** (`opencode/deepseek-v4.1-flash-free`, no key, no account) and so sends the prompt `Reply with the single
word pong` to that service; with `--model provider/name` and `--secret NAME` it uses another provider (`opencode`, `openrouter`,
`anthropic`, `openai`). A free model is for trying it out: the service may keep or use what is sent to it (see its Zen page), so
never run a repository with one.

**A fixed bridge name and rules of the host (opt-in).** To close the Docker host's own services to agent jobs (`sshd` and the others on the gateway address) and
leave only the model server's port open, a rule of the host needs a bridge name that does not change. It is **not** in `docker-compose.yml`: compose removes and makes
again a network whose options changed, so the name would change every installation that updates. Copy
[`docker-compose.agents-bridge.example.yml`](docker-compose.agents-bridge.example.yml) to `deploy/docker-compose.override.yml` (git-ignored; default name `oa-agents`,
`OPENARTIFACT_AGENT_BRIDGE` sets another, at most 15 characters, one per Docker host), start with both files, and use the example rules in
[Security, 5d](../docs/guides/security.md#5d-closing-the-docker-host-to-agent-jobs-rules-of-the-host). The rules are the operator's and are not applied by compose.

**What this does not protect against (read before you use it):** `enable_icc: false` separates the jobs from each other, but a job on
that network can still reach services of the **Docker host** (on the network's gateway address, also `sshd`) and the **internet**. The
model key of an own connection is in the environment of the CLI process and the agent can read it and send it away (a provider that OpenArtifact keeps goes through the relay: the job holds only the token of its run, [Security](../docs/guides/security.md#5c-external-coding-agents-a-trust-boundary-not-a-sandbox-for-the-network)). Unless you switch on the
[egress proxy](#the-egress-proxy-optional), use external agents **only on repositories you trust**; with it the way out is a list, and a listed target is still a way out. Limit what a leaked key is worth: give the agents a LiteLLM virtual key with a budget and an expiry, not a master or long-lived key (what was verified and what not: [Operate the Docker deployment](../docs/guides/operations.md#a-model-key-with-a-budget-and-an-expiry-litellm)). The subscription of Claude.ai is not a supported way to sign
in (Anthropic's terms); use an API key. See [ADR-116](../docs/architecture/adr/116-external-coding-agents-through-the-runner.md).

## The egress proxy (optional)

By default an agent job with network access has the whole internet (see the warning above). The compose profile `egress` changes that, for the operator who switches it on;
**without it nothing changes**. Agent and install jobs then join an **internal** network with no address of the Docker host on it, and one proxy (Squid, service `egress-proxy`,
pinned by digest, 256 MB) is their only way out: it lets a connection through to the hosts of `deploy/egress/allow.txt` and to nothing else. What it closes and what stays open:
[Security, 5e](../docs/guides/security.md#5e-the-egress-proxy-agent-jobs-reach-a-list-of-hosts-and-nothing-else-optional).

Switch it on with three lines in `deploy/.env` (the second names the network the profile brings, the third is the proxy's address in it), then `docker compose -f deploy/docker-compose.yml up -d`
with **no agent job running** (the runner is made again with the new settings):

```bash
COMPOSE_PROFILES=egress
OPENARTIFACT_AGENT_NETWORK=openartifact-agents-egress
OPENARTIFACT_AGENT_PROXY=http://egress-proxy:3128
```

The list is one host per line (`#` starts a comment). `github.com` allows a TLS tunnel (`CONNECT`) to port 443 of that name, `.example.com` also every name below it; `host.docker.internal:4000` allows **any request to that
port**, also plain HTTP and also at a private address: it is the one way to a model server on the Docker host (for a LiteLLM on the host, the agent's base URL is then `http://host.docker.internal:4000`). An IP address is not an entry (use a name);
a line that is none of these stops the proxy at its start and says which line. The shipped list holds the git host `github.com` and what the install of both CLIs needs (`downloads.claude.ai`,
`release-assets.githubusercontent.com`); the model server is yours to add (`api.anthropic.com`, `api.openai.com`, a host of your gateway). Another list: `OPENARTIFACT_EGRESS_ALLOW_FILE` (readable for everyone: the proxy runs as an
unprivileged user); after a change `docker compose -f deploy/docker-compose.yml restart egress-proxy`. The proxy's log, one line per connection with its answer (`TCP_TUNNEL/200`, `TCP_DENIED/403`), is
`docker compose -f deploy/docker-compose.yml logs egress-proxy`: it is also the way to find the host a CLI needs that is not on the list yet.

Things to know:

- **The network has no address of the host** (`gateway_mode_ipv4: isolated`). This option was tried on Docker Engine 29.9.2; whether an older engine knows it was not checked (an engine that does not makes the network's creation fail, not silently open). Without it
  the host's own services would stay reachable on the network's gateway address even though the network is internal.
- **Jobs see each other** in this network (`enable_icc` is on, because with it off a job could not reach the proxy). See [Security, 5e](../docs/guides/security.md#5e-the-egress-proxy-agent-jobs-reach-a-list-of-hosts-and-nothing-else-optional).
- **A proxy is only an address.** What keeps a job in is that its network is internal. The runner therefore looks at the agent network when it starts, and when a proxy is set but the network is not internal (the second line above forgotten) it refuses agent jobs that ask for network and says why.
- **Two more networks** (the internal one and the proxy's way out) need two free address ranges of the Docker daemon, which is a limit on a host with many networks.
- **The CLIs.** Claude Code `2.1.326` and OpenCode `1.19.6` use the proxy variables (tried: a model server over plain HTTP with both, and a model server over HTTPS with Claude Code, which showed up as `CONNECT host:443` at the proxy), and the install job of both CLIs works through the shipped list. OpenCode also asks `models.opencode.ai` and
  `registry.npmjs.org`: the proxy refuses both and a run still works. **Not tried:** OpenCode against an HTTPS provider, other versions of the CLIs, and tools the agent starts itself (an MCP server it starts, a program that ignores the variables: such a program finds no way out, which is the point, but a tool that needs one fails).

## Where to read on

| Topic | Document |
|-------|----------|
| Every setting | [Configuration reference](../docs/guides/configuration.md) |
| Update, backup, restore, key and token rotation, database size, the volume | [Operate the Docker deployment](../docs/guides/operations.md) |
| TLS, `Host`, forwarded headers, cookie | [Run behind a reverse proxy](../docs/guides/reverse-proxy.md) |
| Image name, tags, release | [CI/CD and releases](../docs/guides/CI-CD.md) |
| Deployment architecture | [arc42 chapter 7](../docs/architecture/arc42/07-deployment-view.md) |
