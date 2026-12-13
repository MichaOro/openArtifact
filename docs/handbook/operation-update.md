---
id: operation-update
title: Updating
summary: How to update OpenArtifact to a new version, what to do before (read the notes, wait for or accept the end of running executions, back up), what a restart does to running executions, how to check the result and how to go back.
order: 2260
since: 0.1.0
tags: [update, upgrade, version, tag, migration, restart, interrupted, rollback, downgrade, releases]
---

# Updating

An update replaces the program and brings the database to the new layout. The data stays. The update itself is short, but a **restart ends every execution that is still running**, so there is something to do before it, and something to look at after it.

## Before you update

1. **Read what changed.** [Releases](releases.md) has one entry per version, with the section **Update notes** where a version needs you to do something (a setting to check, a behaviour that changed). Read every entry between your version and the new one. Your version is in the answer of `/health` ([Installing and starting](operation-install.md)); the assistant can list the news with its tool `check_updates` ([The handbook as the assistant's knowledge](assistant-handbook.md)).
2. **Look at what is running.** The page **Executions** has a tile **Running now**; pressing it lists the executions with the state `running` ([The list of executions](executions-list.md)). A program asks `GET /api/v1/executions?status=running` and reads `total` ([Pipelines, runs and executions](api-runs.md)). Wait until the ones that matter have ended, or stop them yourself. Executions that wait in the queue are not lost: the queue survives a restart.
3. **Make a backup**, and keep the secret key with it ([Data and backups](operation-backup.md)). The program only migrates **forward**; the backup is your way back.
4. **Choose the version.** With Docker Compose, the images have the tag `OPENARTIFACT_TAG` in `deploy/.env`. `latest` moves with every release; write a fixed version, for example `OPENARTIFACT_TAG=0.6.0`, and change it when you update.

## Update with Docker Compose

From a released image:

Edit `OPENARTIFACT_TAG` in `deploy/.env` to the new version, then:

```bash
docker compose -f deploy/docker-compose.yml pull
docker compose -f deploy/docker-compose.yml up -d
```

From the source tree: `git pull`, then `docker compose -f deploy/docker-compose.yml up -d --build`.

`up -d` makes the containers again with the new image. At its start the application container takes the lock of the data directory, runs the migrations, checks the database and then serves ([Installing and starting](operation-install.md), "What happens at every start"). The runner is made again as well when its image changed, and at its start it removes the job containers an earlier runner left behind.

A migration that fails ends the start, and the container does not become healthy. `docker compose -f deploy/docker-compose.yml logs openartifact` shows `ERROR: Database migration failed. Aborting startup.` and the reason above it.

## Update by hand

Stop the application, install the new version, run `python -m openartifact.migrate` (or `alembic upgrade head`) and start it. If you forget the migration, the start stops with `OpenArtifact cannot start: The database is not up to date (revision ..., expected ...). Run: alembic upgrade head`.

## What a restart does to running executions

Every execution that was running when the application stopped is ended at the next start: its state is `stopped`, its note is **`Interrupted by restart`**, and the system, not a person, is recorded as the one who ended it. This is the same for an update, a crash and a killed container. A wait in a Timer node, a loop and a call to a model do not continue; the state of a loop lives in the memory of the process.

At the next page you open, a window titled `Executions the system ended (3)` (with the real number) lists them. For each one you can **Open** it, **Rerun** it (with the published version of its pipeline), or **Acknowledge** it. **Show in the overview** and **Acknowledge all** are at the bottom; closing the window counts as seen. A program reads the same list with `GET /api/v1/executions?end_cause=any&acknowledged=false` ([Live updates and monitoring](executions-monitoring.md), [The states of an execution](executions-states.md)).

A start that was waiting in the queue stays in the queue, and the application looks at it again as soon as it is up.

## After the update

1. `docker compose -f deploy/docker-compose.yml ps` shows `(healthy)` for the application and the runner after about 30 seconds.
2. `GET /health` names the new `version`.
3. Open the application. Acknowledge or rerun the executions of the window above.
4. Look at the start of the log for warnings ([Maintenance](operation-maintenance.md)), and at a window of start notes if one comes up.
5. Run a pipeline you know.

## Going back

There is no command that returns the database to an older version. The migrations only go forward, and some of the steps back would delete data on purpose. The way back is the backup you made before:

1. Stop the application.
2. Set `OPENARTIFACT_TAG` to the old version (or install it again).
3. Restore the backup ([Data and backups](operation-backup.md)).
4. Start. Everything done after the backup is gone.

If you start an old version on a database that a newer one has migrated, it refuses: `OpenArtifact cannot start: The database comes from a newer version of OpenArtifact (revision ..., this version knows up to ...). Update OpenArtifact, or use a data directory of this version (OPENARTIFACT_DATA_DIR).`

## Typical mistakes

| What you see | Cause and cure |
|--------------|----------------|
| Executions with `Interrupted by restart` after an update | They were running when the application restarted. Rerun them, or acknowledge them. Next time look at **Running now** first. |
| The new version does not appear after `up -d` | The tag did not change, or `pull` was not run. Check `OPENARTIFACT_TAG` and the version in `/health`. |
| `OpenArtifact cannot start: The database comes from a newer version ...` | An older program on a newer database. Use the newer version, or restore the backup made before the update. |
| `openartifact restore: The backup is at revision ..., which this version does not know: use the newer version` | The same, when restoring. |
| The browser shows the old pages | Reload the page. The files of a new build have new addresses, so a reload loads them. |
| An Execute Command node fails after an update | The node is off by default: set `OPENARTIFACT_CODE_NODES_ENABLED=true` ([Settings for code, HTTP and coding agents](operation-config-code.md)). |

## Limits

- There is no update while the application runs, and no rolling update: one process serves a data directory.
- The application does not tell you that a new version exists. Look at [Releases](releases.md), or ask the assistant to check.
- There is no way to let running executions finish before the stop. When the application stops it cancels them after a few seconds, and the next start ends them as described above.

## Related pages

- [Operation and administration](operation.md)
- [Data and backups](operation-backup.md)
- [Releases](releases.md)
- [The queue and the limits of a run](executions-queue.md)
