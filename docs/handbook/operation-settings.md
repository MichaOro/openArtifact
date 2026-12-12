---
id: operation-settings
title: Instance settings and personal settings
summary: Which settings belong to the installation (the environment) and which are changed in the application (Settings and its tabs), where each one is, and that the personal settings live in the database and are part of every backup.
order: 2240
since: 0.1.0
tags: [settings, personal, instance, environment, tabs, general, data storage, execution, runtimes, assistant, handbook]
---

# Instance settings and personal settings

OpenArtifact has two kinds of settings, and it helps to know which is which when something has to be changed.

- **Instance settings** belong to the installation. They are environment variables, set by the person who runs it, read when the application starts ([The settings of the environment](operation-config.md)). Nobody changes them in the browser. A few are shown there, read-only.
- **Personal settings** are changed in the application, at once, by the person who uses it. They are stored in the database, so a backup holds them and a restore brings them back. The application has one set of them.

## Where the settings are in the application

The entry **Settings** in the sidebar opens a group with three entries: **LLM providers**, **Credentials** and **Personal**. The page **Personal** has tabs. The fields of **General** and **Data storage** take effect at once (the page says `Saved.`). The tabs **Execution** and **Assistant** have a **Save** button of their own.

| Tab | What is in it | More |
|-----|---------------|------|
| **General** | The sections **Display** (mark resolved references, board view, accordions, parent progress), **Execution** (**Show the emergency stop**, **Limit parallel executions**, **Decimal separator**), **Notifications** (how long each type stays and how many stand at once) and **Weighted quota**. | [The queue and the limits of a run](executions-queue.md), [Notifications and limits](automation-notifications.md) |
| **Data storage** | The limits of what is kept (executions per card, the longest stored output, the days after which outputs are emptied, the limit for all executions, the automatic cleaning, the warning size), and on the right the **Database** panel with its size and the buttons **Preview**, **Clean now** and **Shrink database**. | [What is kept and for how long](executions-retention.md), [Maintenance](operation-maintenance.md) |
| **Execution** | The limits of one execution: **Steps per execution**, **Time limit per execution**, **Items per list**, **Rounds per Repeat**, **Workbench files**, **Workbench file size**, **Workbench total size**. Under them the line `Runs at the same time:` with the number from `OPENARTIFACT_MAX_CONCURRENT_RUNS`, which cannot be changed here. The column **Sizes** holds **Content length**, **Size of a value kept whole** and **Default size of a Build Context package** ([Sizes and limits of data](passing-data-limits.md)), the operator's size of a request and of the inputs of a call (read only) and the notes of the server; one Save stores both columns. | [The queue and the limits of a run](executions-queue.md) |
| **Runtimes** | The coding-agent programs: **Install**, **Update to ...**, **Back to previous version ...**, with the version the operator pinned. | [Claude Code and OpenCode](agent-tools-runtime-external.md) |
| **Assistant** | The provider, the model, the tools, **Allow writes**, the limits of a conversation and the section **Handbook** with **Update handbook**. | [Settings of the assistant](assistant-settings.md), [The handbook as the assistant's knowledge](assistant-handbook.md) |

The tab **Runtimes** is there only for the operator: a call that is not the operator's gets the answer 403, and the tab stays hidden (an access token made in Credentials is not the operator, see [Getting in](api-access.md)). The tab **Execution** can also be reached by the old address `/settings/run-limits`, which sends you to it.

Outside Settings, two more things are the operator's to keep in order. The **Retention** button of the page **Executions** opens the rules for deleting old executions ([What is kept and for how long](executions-retention.md)). The credentials, tokens and LLM providers have their own pages under Settings; the chapter on credentials and security explains them.

## Which place decides what

| I want to change ... | Where |
|----------------------|-------|
| How many runs go at the same time in the whole application | `OPENARTIFACT_MAX_CONCURRENT_RUNS` (environment, restart) |
| How many executions one person lets run at once | **Limit parallel executions** in **General**, section **Execution** |
| How long and how many steps one execution may take | **Execution** tab |
| How long a text may be, how large a value an execution keeps whole, how large a Build Context package is | **Execution** tab, column **Sizes** |
| How many executions a card keeps | The number of the instance is `OPENARTIFACT_EXECUTION_HISTORY_DEFAULT_KEEP`; **Executions kept per artifact** in **Data storage** replaces it for you |
| What a cleaning pass deletes, and when | **Data storage**: the limits, **Clean automatically** and the **Database** panel |
| Whether Execute Command nodes run | `OPENARTIFACT_CODE_NODES_ENABLED` (environment, restart) |
| The emergency stop | **Show the emergency stop** offers the switch; the switch itself is **STOP** on the page **Executions** ([Stop, rerun and delete](executions-control.md)) |
| The handbook the assistant reads | **Update handbook** in the **Assistant** tab |
| The address, the port, the token, the log level | Environment ([The settings of the environment](operation-config.md)) |

## The handbook update needs the internet

The handbook is the one thing the application downloads for itself, and only when you press **Update handbook**: it loads the pages from the public repository over HTTPS (host `codeload.github.com`). Nothing is fetched at start and nothing on a timer. An installation with no way to that host shows `Update failed (...)` with the reason, and the assistant has no handbook until it can ([The handbook as the assistant's knowledge](assistant-handbook.md)).

## Typical mistakes

| What you see | Cause and cure |
|--------------|----------------|
| You changed an environment variable in the application and cannot find it | It is not in the application. Environment variables are changed in the file of the installation and need a restart. |
| `Runs at the same time:` cannot be edited | It is an instance setting. Change `OPENARTIFACT_MAX_CONCURRENT_RUNS` and restart. |
| The tab **Runtimes** is missing | You are not the operator (for example, you sign in with a managed access token). Sign in as the operator. |
| After a restore, the settings are those of the backup | The personal settings are in the database. A restore brings back the ones of its time ([Data and backups](operation-backup.md)). |

## Limits

- There is no page in the application that shows or changes the environment variables.
- The application has one person's settings. It does not keep different settings for different people.

## Related pages

- [Operation and administration](operation.md)
- [The settings of the environment](operation-config.md)
- [Maintenance](operation-maintenance.md)
