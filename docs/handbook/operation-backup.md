---
id: operation-backup
title: Data and backups
summary: Where the data of an installation lives, how to back it up and restore it with the commands of the program, what a backup does and does not contain, and how to move an installation to another machine.
order: 2250
since: 0.1.0
tags: [backup, restore, data, sqlite, volume, move, secret key, migrate, database]
---

# Data and backups

Everything OpenArtifact stores is **one SQLite database file** in the data directory: cards, pipelines, executions and their step outputs, the files of executions and of the Workbench, the personal settings, the stored credentials (encrypted) and the hashes of access tokens. The data directory also holds the file `openartifact.lock` (see [Installing and starting](operation-install.md)) and, while the application runs, two helper files of the database named `openartifact.db-wal` and `openartifact.db-shm`. While a GitHub MCP node reads code, a folder `github-copies` holds throw-away copies of the repository; they are removed when the node ends and at the next start, and a backup does not need them. Nothing else the application needs is stored outside the database.

| Installation | Where the data is |
|--------------|-------------------|
| Docker Compose | In the volume `openartifact-data`, mounted as `/data`. Under the default project name the full name is `deploy_openartifact-data`. `docker volume inspect deploy_openartifact-data` shows where it is on the host. |
| By hand | In the folder `OPENARTIFACT_DATA_DIR`, the file `OPENARTIFACT_DATABASE_FILENAME` (default `openartifact.db`). |

**Do not copy the live file with `cp`.** The database is in write-ahead mode, so a copy made while the application runs can be incomplete. Use the command of the program.

## Make a backup

The program has a command `backup`. It copies the database with the backup function of SQLite, which is consistent while the application runs and while it writes, and then checks the copy (`PRAGMA integrity_check`).

```bash
openartifact backup /safe/place/openartifact-2026-12-07.db
```

The target must be a file that does not exist: the command refuses to overwrite one with `openartifact backup: ... exists: give a new file`. On success it says `backup written and checked: <path>`. The file is readable by its owner only (mode 600).

With Docker Compose, write the backup to your host without leaving a copy on the volume. The target `-` writes to standard output:

```bash
docker compose -f deploy/docker-compose.yml exec -T openartifact openartifact backup - > openartifact-2026-12-07.db
```

`-T` is needed: it keeps Docker from changing the bytes. Keep the **`.db` file only**. Next to a backup file you will find two small helper files with the endings `-wal` and `-shm`; the `.db` file is complete without them, so copy and keep only the `.db` file. A backup to standard output leaves two such files with a name that starts `.backup-` in the data directory; they can be deleted.

A backup can be made at any time. Make one before every update ([Updating](operation-update.md)), before **Shrink database** ([Maintenance](operation-maintenance.md)) and on a schedule (cron or a timer on the host). The application does not schedule backups itself.

### What a backup contains, and what it does not

| In the backup | Not in the backup |
|---------------|-------------------|
| Cards, lanes, pipelines, actions, agents, guards | `deploy/.env`: the access token, the secret key and every other setting |
| Executions, steps and their outputs, **in clear text** | The programs of coding agents (the volume `openartifact-agent-tools`) |
| The files of executions and of the Workbench | The workspaces of the runner (folders on the host) |
| The personal settings, the retention rules, the loaded handbook | The log |
| Stored credentials, **encrypted**, and the hashes of access tokens | |

Treat the file like the data in it: step outputs can hold anything your pipelines handled. Encrypting the file at rest is the job of the tool that stores it.

**The secret key is not in the backup, and the backup is useless for the stored credentials without it.** The credentials are encrypted with a key made from `OPENARTIFACT_SECRET_KEY`. Keep the key that belongs to a backup safe and **apart from it**. A restore with another key leaves the credentials unreadable. The steps to change the key are in [How credentials are stored](security-storage.md).

## Restore a backup

`openartifact restore FILE` puts a backup in the place of the database. It works **only while the application is stopped**: it needs the lock of the data directory and refuses while another process holds it.

```bash
docker compose -f deploy/docker-compose.yml stop openartifact
docker compose -f deploy/docker-compose.yml run --rm --no-deps -v "$PWD":/backup:ro --entrypoint openartifact openartifact restore /backup/openartifact-2026-12-07.db
docker compose -f deploy/docker-compose.yml up -d
```

By hand, stop the application and run `openartifact restore /safe/place/openartifact-2026-12-07.db`. The command checks the file first:

- it must pass the integrity check and hold an OpenArtifact database;
- it must be at a revision this version knows. A backup of a **newer** version is refused. A backup of an **older** version is accepted and migrated forward at the next start.

On success it says `restored (revision 0105); the next start migrates it forward` (the number is the revision of the backup). Then:

- the changes made after the backup are lost;
- **every browser session of the backup's time ends**: everybody signs in again, and a sign-out or a revocation made after the backup does not come back;
- the managed access tokens of the backup are active again, including ones you revoked since. The command says how many (`... managed token(s) of the backup are active again: revoke under Credentials what was revoked since`). Revoke them again;
- the old `-wal` and `-shm` files are removed, and the new file is readable by its owner only.

## Move an installation

1. Stop the old application and make a backup (`openartifact backup`).
2. On the new machine install OpenArtifact of the **same or a newer version** ([Installing and starting](operation-install.md)); do not start it yet, or stop it again.
3. Copy `deploy/.env`, or at least the `OPENARTIFACT_SECRET_KEY` of the old installation, into the new one.
4. Restore the backup with the command above.
5. Start. The migrations bring the database to the version of the new installation. Open the application and check a card, an execution and a stored credential.

What does not move with the database: the programs of coding agents (install them again in **Settings > Personal > Runtimes**), the workspaces of the runner, and the address (set `OPENARTIFACT_ALLOWED_HOSTS` and the proxy for the new name, see [Behind a reverse proxy](operation-proxy.md)).

## Typical mistakes

| Message | Cause and cure |
|---------|----------------|
| `openartifact backup: There is no database at ...` | The command looks at the data directory of its own settings. Check `OPENARTIFACT_DATA_DIR`, and run it inside the container with `exec`. |
| `openartifact backup: ... exists: give a new file` | The target exists. Give a new name. |
| `openartifact restore: ... is not a SQLite database (...)` | The file is not a backup, or it was damaged in the copy. |
| `openartifact restore: ... holds no OpenArtifact database (no migration revision)` | A valid SQLite file that is not an OpenArtifact database, for example an empty file. |
| `openartifact restore: The backup is at revision ..., which this version does not know: use the newer version` | The backup comes from a newer version. Install that version, or restore an older backup. |
| `openartifact restore: The data directory ... is in use by another OpenArtifact process ...` | The application still runs. Stop it first. |
| After a restore every stored credential fails | The secret key is not the one that wrote the backup. Put that key back in `OPENARTIFACT_SECRET_KEY`. |

## Limits

- The program makes and restores backups of the whole database. It cannot restore a single card or a single execution.
- A backup holds the data of one moment. There is no log of changes between two backups.
- Backups are not scheduled, rotated or encrypted by the application.

## Related pages

- [Operation and administration](operation.md)
- [Updating](operation-update.md)
- [Maintenance](operation-maintenance.md)
