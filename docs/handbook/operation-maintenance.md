---
id: operation-maintenance
title: Maintenance
summary: The commands of the openartifact program, where the log is and what it says, the notes about problems found at start, and how the database is kept small with cleaning passes and retention.
order: 2270
since: 0.1.0
tags: [maintenance, cli, commands, rekey, registry, logs, log level, cleaning, vacuum, startup notes, exit status]
---

# Maintenance

This page is for the everyday care of a running installation: the commands of the program, the log, the notes the application makes about itself at start, and the size of the database.

## The commands of the program

`openartifact` without a word starts the server. A first word that is not an option is a command. `openartifact help` (also `--help` and `-h`) lists them:

| Command | What it does |
|---------|--------------|
| `registry [--json]` | Prints what the application loaded at start: its parts, what was refused and why. `--json` gives the same as data. Use it to see why a part is missing. |
| `rekey` | Writes every stored credential again with the current `OPENARTIFACT_SECRET_KEY`. Values written with a key of `OPENARTIFACT_SECRET_KEYS_PREVIOUS` are opened with it. It runs **while the application is stopped**. The steps around it are in [How credentials are stored](security-storage.md). |
| `backup TARGET` | Copies the database to `TARGET` (`-` is standard output) and checks the copy ([Data and backups](operation-backup.md)). |
| `restore SOURCE` | Puts a backup in the place of the database, with the application stopped ([Data and backups](operation-backup.md)). |
| `external status`, `external install NAME`, `external ping NAME` | The operator's commands for coding agents: look at the runner, the image and the tools volume; install a fixed version of a program; send a minimal prompt through it ([Claude Code and OpenCode](agent-tools-runtime-external.md)). |

With Docker Compose run them in the container: `docker compose -f deploy/docker-compose.yml exec openartifact openartifact backup -` (`exec -T` when the output goes into a file). A command that needs the application stopped is run with `run --rm --no-deps --entrypoint openartifact openartifact ...`.

Two more programs belong to the same family. `python -m openartifact.migrate [upgrade | downgrade CHAIN REVISION]` brings the database to the newest layout (since 0.4.0; `alembic upgrade head` does the same). The image runs it for you at every start. `python -m openartifact.process_lock COMMAND` runs a command while it holds the lock of the data directory; the image uses it for the migration.

**A word that is not a command starts the server.** `openartifact backp` is not an error: the application starts. Only options and unknown words behave so. Read the first lines of the output.

### Exit status

| Status | Meaning |
|--------|---------|
| `0` | Done. |
| `1` | The command could not do its work and said why (`openartifact backup: There is no database at ...`). `rekey` ends with `1` when a value is not readable with any key and names it. |
| `2` | The start was refused with one sentence (`OpenArtifact cannot start: ...`), a migration stopped, or the command was used wrongly. A wrong use prints `usage: openartifact [rekey | backup TARGET|- | restore SOURCE]`. |
| `3` | Another process holds the lock of the data directory (the image's entrypoint and `python -m openartifact.process_lock`). |

## The log

The application writes its log to **standard output**, one line per event, in the form

```
2026-12-07T09:30:00+0000 [INFO    ] openartifact.lifecycle: Starting OpenArtifact 0.6.0 on 127.0.0.1:2909
```

With Docker: `docker compose -f deploy/docker-compose.yml logs -f --tail 100 openartifact`; the runner has its own (`logs runner`) and names each job, never its secrets. By hand, the log is wherever you send standard output.

`OPENARTIFACT_LOG_LEVEL` sets the level: `DEBUG`, `INFO` (default), `WARNING`, `ERROR`, `CRITICAL`. At `INFO` the start says the version, the environment (`production` unless `OPENARTIFACT_DEBUG`), the level, the data directory and what was loaded. Warnings are logged for an open instance (no token), the default secret key, weak settings and an unsandboxed runtime. `DEBUG` is verbose; use it for a short investigation. Libraries that talk a lot (`mcp`, `httpx`) only log warnings unless the level is `DEBUG`.

The configured token and secret key, and the values of credentials a node is using, are **masked** in log lines (`***`). Read a log before you paste it into a message anyway.

## Notes about problems the application found

Some problems do not stop the start but are worth knowing. The application writes them to the log and shows the ones you have not acknowledged in a window that opens on every page. The window has a count in its heading; the same window lists the executions ended by a restart ([Updating](operation-update.md)) as a second part. Nothing in it can be opened or changed: it says what to fix, and you fix it in the environment or on the host and restart.

| Headline | Meaning |
|----------|---------|
| `Unknown setting OPENARTIFACT_...` | A name with the prefix that is not a setting; with `Did you mean ...?` when it is close to one. |
| `Weak security setting: ...` | A token or key with few different characters, or a token with no `OPENARTIFACT_ALLOWED_HOSTS`. |
| `Runner directory not reachable: ...` | Execute Command is on and the folder of the runner's socket is missing. |
| `Automatic data cleaning failed` | A cleaning pass failed; the text says why. It goes away when a pass works again. |
| `Distribution ... was refused and is not active` | An installed addition (a distribution) was refused at start; the text names it and the reason. |

`Acknowledge` and `Acknowledge all` mark a note as seen; a note you acknowledged does not come back unless its wording changes. Closing the window or pressing Escape acknowledges nothing, and a reload does not either. A note that no longer applies disappears by itself.

## Keeping the database small

The database grows with every execution: each one stores a copy of the pipeline it ran, its steps and their outputs. Three things keep it in bounds:

1. **The number of executions kept per card.** `OPENARTIFACT_EXECUTION_HISTORY_DEFAULT_KEEP` (50) for the installation, replaced by the personal setting **Executions kept per artifact**. `0` keeps all and lets the file grow without end.
2. **The Data storage limits** in **Settings > Personal > Data storage**: the longest stored output of a step and of an execution, the days after which outputs are emptied, a limit for the data of all executions, the interval of the automatic cleaning, and the size at which the page warns. All are empty or off until you set them. [What is kept and for how long](executions-retention.md) describes each.
3. **Retention rules** on the page **Executions** (the button **Retention**) delete executions by their state, pipeline, age and place.

The **Database** panel on the right of the tab shows the size of the database file and of its write-ahead log, the free pages, the biggest tables, the data of all executions, whether the automatic cleaning is on and when it runs next, and the last pass.

- **Preview** shows what a pass would delete or empty. Nothing changes.
- **Clean now** asks first, then does exactly that, and cuts the write-ahead log to zero. A pass applies only your limits and rules. Cards, comments and their history are never deleted by it, and neither is a running execution.
- **Shrink database** rewrites the whole file so that unused space returns to the disk. It needs about as much free disk space as the file takes and holds the database for a moment. Make a backup first ([Data and backups](operation-backup.md)).

Security events are kept for `OPENARTIFACT_SECURITY_EVENTS_KEEP_DAYS` days (365) and cleaned at every start. The database gives freed pages back to the file system when rows are deleted, so deleting executions makes the file smaller once the write-ahead log has been written back, which a cleaning pass does.

## Typical mistakes

| What you see | Cause and cure |
|--------------|----------------|
| `openartifact rekey: The data directory ... is in use by another OpenArtifact process ...` | `rekey` needs the application stopped. Stop it, run the command with `run --rm`, start it again. |
| `openartifact rekey: OPENARTIFACT_SECRET_KEY is not set to a key of your own` | The command reads the same settings as the application. Give it the environment of the installation. |
| `rewritten with the current key: 0, already current: 3, NOT readable with any key: NAME` | A credential no key opens. Put the key that wrote it into `OPENARTIFACT_SECRET_KEYS_PREVIOUS` and run it again. |
| The file of the database stays large after you deleted executions | The space is returned at the next cleaning pass or by **Shrink database**. |
| `Shrinking needs about 120 MiB of free disk space and 80 MiB are free` | **Shrink database** needs about as much free disk space as the file takes (the numbers are yours). Free some, or move the data directory. |
| A typing error in a command starts the server | See above: only the listed words are commands. |

## Limits

- The log is standard output only. The application does not write log files, rotate them or send them anywhere.
- There is no command that shows or changes settings. Settings are the environment ([The settings of the environment](operation-config.md)).
- The application does not restart itself and has no button to restart it.
- Cleaning never deletes cards, comments or their history. Nothing in the application deletes those but you.

## Related pages

- [Operation and administration](operation.md)
- [Updating](operation-update.md)
- [What is kept and for how long](executions-retention.md)
- [Diagnosing a problem](troubleshooting-diagnose.md)
