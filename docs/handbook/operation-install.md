---
id: operation-install
title: Installing and starting
summary: How to install OpenArtifact with the shipped compose file or start it without Docker, which services, volume, ports and files that uses, what happens at every start and how to check that it runs.
order: 2210
since: 0.1.0
tags: [install, docker, compose, start, health, migrations, lock, port, env, native]
---

# Installing and starting

This page is for the person who runs the installation. It shows the two ways to start OpenArtifact, what each one sets up, what the application does at every start and how to see that it is healthy. The settings are listed on [The settings of the environment](operation-config.md); the chapter page [Operation and administration](operation.md) says where everything else is.

## With Docker Compose

The repository ships one compose file, `deploy/docker-compose.yml`, and a template for its settings, `deploy/.env.example`. Run every command from the root of the repository.

1. Copy the template: `cp deploy/.env.example deploy/.env`. The file has to be named `deploy/.env`, next to the compose file.
2. Edit `deploy/.env`: set `OPENARTIFACT_API_TOKEN` and `OPENARTIFACT_SECRET_KEY`, each to a random text of at least 32 characters (`openssl rand -hex 32` makes one). Do not change the secret key later: the stored credentials are encrypted with it.
3. Start: `docker compose -f deploy/docker-compose.yml up -d --build`. Without `--build` the compose file uses the released image named in it (see [Updating](operation-update.md)).
4. Look at it: `docker compose -f deploy/docker-compose.yml ps` shows the state of every service, with `(healthy)` after about 30 seconds.
5. Open `http://localhost:2909` and sign in with the token.

`docker compose -f deploy/docker-compose.yml down` stops it; the data stays. `down -v` also deletes the volumes, and with them the database: never use it unless you want that.

### What the compose file starts

| Service | What it is | Notes |
|---------|-----------|-------|
| `openartifact` | The application. | Restarts by itself (`restart: unless-stopped`). Read-only root file system, no extra rights, at most 256 processes and 1 GB of memory. Health check every 30 seconds. |
| `runner` | The service that starts one container for each Execute Command, Code node or coding-agent job. | It is the only service with the Docker socket, has no network and does not read `deploy/.env`. See [Agent runtimes](agent-tools-runtime.md). |
| `agent-image` | Pulls the image for coding agents and ends at once. | It shows as `Exited (0)`. That is not a failure. |
| `egress-proxy` | A filter for the traffic of coding-agent jobs. | Only with the compose profile `egress` (`COMPOSE_PROFILES=egress` in `deploy/.env`). Off by default. |

| Volume | Holds |
|--------|-------|
| `openartifact-data` | `/data` in the container: the database, its lock file, and nothing else the application needs. Under the default project name its full name is `deploy_openartifact-data`. |
| `runner-socket` | The socket through which the application talks to the runner. |
| `agent-tools` | The programs of the coding agents (by default named `openartifact-agent-tools`). |

### Address and port

The application listens on `0.0.0.0` inside its container (the image sets that itself), and the compose file publishes the port on **`127.0.0.1:2909` only**: from another machine nothing connects. The compose-only variables below change that. A published address other than loopback needs a token and, outside a network you trust, a proxy with TLS ([Behind a reverse proxy](operation-proxy.md)).

These variables are read by the compose file, not by the application. Put them in `deploy/.env` or the shell:

| Variable | Default | Effect |
|----------|---------|--------|
| `OPENARTIFACT_BIND` | `127.0.0.1` | The host address the port is published on. `0.0.0.0` opens it to the network. |
| `OPENARTIFACT_PUBLISHED_PORT` | `2909` | The port on the host. |
| `OPENARTIFACT_TAG` | `latest` | The version of the images. `latest` moves with every release: set a fixed one, for example `0.6.0`. |
| `OPENARTIFACT_DOCKER_SOCKET` | `/var/run/docker.sock` | The Docker socket the runner uses. |
| `OPENARTIFACT_AGENT_IMAGE`, `OPENARTIFACT_AGENT_TOOLS_VOLUME`, `OPENARTIFACT_AGENT_NETWORK` | the agent image of the same tag, `openartifact-agent-tools`, `openartifact-agents` | Names for coding agents. Change them only for a second installation on the same Docker host. |
| `OPENARTIFACT_AGENT_PROXY`, `OPENARTIFACT_EGRESS_ALLOW_FILE`, `COMPOSE_PROFILES` | empty, `./egress/allow.txt`, empty | The egress proxy for coding agents. |

The port inside the container is `OPENARTIFACT_PORT` (read by the application too); the mapping and the health check follow it.

## Without Docker

You need a Python environment with OpenArtifact installed and a folder with `alembic.ini` and `alembic/` (the source tree has them). From the source tree:

```bash
printf 'OPENARTIFACT_DATA_DIR=./.data\n' > .env
python -m openartifact.migrate
openartifact
```

- The application reads its settings from the process environment and from a file named `.env` in the **working directory**. A name in the environment wins over the file.
- The default data directory is `/data`, which an ordinary user cannot write. Set `OPENARTIFACT_DATA_DIR` as above.
- A native start listens on `127.0.0.1:2909`. Another address is `OPENARTIFACT_HOST`; set a token first.
- **A native start does not create the tables.** A data directory without a database file passes the check, the application makes an empty file, and the pages then fail. Run `python -m openartifact.migrate` (since 0.4.0; `alembic upgrade head` does the same and still works) before the first start and after every update.
- The Execute Command node, the Code node and coding agents need the runner, which only the compose file brings. Without it they fail ([Agent runtimes](agent-tools-runtime.md)).

## What happens at every start

In the image, `scripts/docker-entrypoint.sh` does the first two steps; by hand you do them yourself.

1. **The lock.** One application may use a data directory at a time. The start takes an exclusive lock on the file `openartifact.lock` in the data directory. If another process holds it, the entrypoint prints `ERROR: The data directory is in use by another OpenArtifact process. Aborting startup.` and exits with status 3. The lock ends with the process, however it ends; the file stays and needs no cleanup.
2. **The migrations.** The database is brought to the newest layout. If a migration fails, the start ends with `ERROR: Database migration failed. Aborting startup.` and the log above it says why.
3. **The check.** Before the server starts, the command checks three things and prints one sentence if one is wrong: the data directory is not writable, the port is taken, the database does not fit the code. Each ends the start with status 2. A new installation (no database file yet) passes.
4. **The steps of the application**, in this order: the log lines about the settings and their warnings; the connection to the database; the cleaning of old security events and the notes about weak settings (see [Maintenance](operation-maintenance.md)); the end of every execution that was still running (see [Updating](operation-update.md)); the views of the guard actions; the handbook for the assistant; the background tasks.

The log (standard output) names the version and the registry at the start (`Starting OpenArtifact <version> on 127.0.0.1:2909`) and warns about an open instance, the default secret key and weak settings.

## Is it running?

`GET /health` answers without a token and with any `Host` header:

```json
{"status": "ok", "application": "OpenArtifact", "version": "0.6.0", "uptime_status": "running"}
```

The answer means the process serves requests; it does not test the database. A failed migration shows as a container that exits, not as `unhealthy`. The `version` is the one to name when you ask for help ([Diagnosing a problem](troubleshooting-diagnose.md)). `GET /api/info` (with the token) adds the environment, `production` or `development`.

## Typical mistakes

| Message | Cause and cure |
|---------|----------------|
| `OpenArtifact cannot start: The application would listen on '0.0.0.0' (OPENARTIFACT_HOST), not on this machine only, and no access token is set, ...` | A start on a network address without a token. Set `OPENARTIFACT_API_TOKEN` (and the secret key), or, if open access on that network is what you want, `OPENARTIFACT_ALLOW_OPEN_NETWORK=true`. In Docker an empty token in `deploy/.env` causes it. |
| `OPENARTIFACT_API_TOKEN must have at least 32 characters` | The token is too short. |
| `OPENARTIFACT_SECRET_KEY must be set to a secret of your own when an API token is used` | A token is set and the secret key is empty or the default `change-me-in-production`. A key shorter than 32 characters is refused too. |
| `OpenArtifact cannot start: Port 2909 is already in use on 127.0.0.1. ...` | Another program, maybe another OpenArtifact, has the port. Stop it or set `OPENARTIFACT_PORT`. |
| `OpenArtifact cannot start: The data directory /data is not writable for this user. ...` | Fix the permissions or set `OPENARTIFACT_DATA_DIR`. |
| `OpenArtifact cannot start: The database is not up to date (revision ..., expected ...). Run: alembic upgrade head` | After an update by hand. Run `python -m openartifact.migrate`. |
| `OpenArtifact cannot start: The database comes from a newer version of OpenArtifact ...` | The file was written by a newer version. Use that version or another data directory ([Updating](operation-update.md), "Going back"). |
| A traceback ending in `1 validation error for Settings` and the name of the setting | A value of the wrong type or outside its range, for example `OPENARTIFACT_PORT=abc`. Fix the value. |

## Limits

- One process per data directory, and one data directory per installation. Two applications cannot share a database.
- The database is SQLite. Another database for the application itself is not possible.
- There is no restart button in the application. You restart with Docker or by ending and starting the process.

## Related pages

- [Operation and administration](operation.md)
- [The settings of the environment](operation-config.md)
- [Data and backups](operation-backup.md)
- [Behind a reverse proxy](operation-proxy.md)
