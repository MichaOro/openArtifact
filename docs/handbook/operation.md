---
id: operation
title: Operation and administration
summary: The chapter for the person who runs one installation of OpenArtifact, from install and start to settings, backup, update, care and a proxy in front.
order: 2200
since: 0.1.0
tags: [operation, administration, operator, install, configuration, backup, update, maintenance, proxy]
---

# Operation and administration

This chapter is for the **operator**: the person who installs one OpenArtifact, keeps it running and decides what it may do. Most other chapters are about using the application. This one is about the installation around it. The assistant answers questions about it from these pages too.

## The words of this chapter

| Word | Meaning |
|------|---------|
| Installation, instance | One running OpenArtifact with its data. |
| Operator | The person who runs the installation. They set the environment and may do what a user may not, such as installing coding-agent programs. |
| Environment | The variables with the prefix `OPENARTIFACT_`, in the process or in a `.env` file. They are read when the application starts. |
| Data directory | The folder with the database file and the lock file. In Docker it is the volume `openartifact-data`, mounted as `/data`. |
| Migration | A step that brings the database to the layout of a new version. It runs at every start. |
| Runner | The separate service that starts a container for every Execute Command, Code node or coding-agent job. |
| Backup | A checked copy of the database, made with `openartifact backup`. |

## The pages of this chapter

| Page | What it says |
|------|--------------|
| [Installing and starting](operation-install.md) | The compose file, its services, volume and ports, a start without Docker, what happens at every start, the health check and the messages of a start that fails. |
| [The settings of the environment](operation-config.md) | Every variable for the server, the log, the limits and access, with default and range. |
| [Settings for code, HTTP and coding agents](operation-config-code.md) | The variables for Execute Command, Code nodes, files, HTTP and coding agents, and the settings and floors of the runner. |
| [Instance settings and personal settings](operation-settings.md) | Which settings are in the environment and which in the application, and where each tab of Settings is. |
| [Data and backups](operation-backup.md) | Where the data is, backup, restore, what a backup holds and how to move an installation. |
| [Updating](operation-update.md) | What to do before and after an update, what a restart does to running executions, how to go back. |
| [Maintenance](operation-maintenance.md) | The commands of the program, the log, the notes of the start, cleaning and the size of the database. |
| [Behind a reverse proxy](operation-proxy.md) | What the proxy must pass on and which settings go with it. |

## I want to ...

| I want to ... | Page and section |
|---------------|------------------|
| Install OpenArtifact with Docker | [Installing and starting](operation-install.md), "With Docker Compose" |
| Start it without Docker | [Installing and starting](operation-install.md), "Without Docker" |
| See that it runs and which version it is | [Installing and starting](operation-install.md), "Is it running?" |
| Find out why it does not start | [Installing and starting](operation-install.md), "Typical mistakes" |
| Change the port, the address or the log level | [The settings of the environment](operation-config.md) |
| Allow Execute Command nodes or set the memory of a job | [Settings for code, HTTP and coding agents](operation-config-code.md) |
| Know whether a setting is in the environment or in the application | [Instance settings and personal settings](operation-settings.md) |
| Back up the data, restore it, move to another machine | [Data and backups](operation-backup.md) |
| Update to a new version without losing running work | [Updating](operation-update.md), "Before you update" |
| Go back to an older version | [Updating](operation-update.md), "Going back" |
| Read the log | [Maintenance](operation-maintenance.md), "The log" |
| Make the database smaller | [Maintenance](operation-maintenance.md), "Keeping the database small" |
| Put the application behind nginx or another proxy | [Behind a reverse proxy](operation-proxy.md) |
| Change tokens, credentials or the secret key | [Credentials and security](security.md) |
| Read what changed in a version | [Releases](releases.md) |

## What this chapter does not cover

- Tokens, credentials, single sign-on and the secret key as a security matter are in [Credentials and security](security.md). This chapter only says where the settings are.
- Running OpenArtifact for several people, on several machines, or with another database is not possible: one process uses one SQLite database in one data directory.
- Installing Docker, a proxy or a certificate is outside the product.

## Related pages

- [Getting started](getting-started.md)
- [Getting in: tokens and checks](api-access.md)
- [Agent runtimes](agent-tools-runtime.md)
- [What is kept and for how long](executions-retention.md)
- [Troubleshooting](troubleshooting.md)
