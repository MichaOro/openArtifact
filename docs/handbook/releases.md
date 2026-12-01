---
id: releases
title: Releases
summary: What each version of OpenArtifact brought, one entry per version with the new features, changes, security and performance improvements and the notes for an update.
order: 90
since: 0.1.0
tags: [releases, updates]
---

# Releases

This page lists what each version of OpenArtifact brought: what is new, what changed, what became safer or faster, and what to do when you update. The assistant reads it with the tool `check_updates` to tell you what happened between the version you run and the newest one. Version 0.1.0 is the first release, so it is the first entry; the entries of later versions are added by the owner with each release.

## How an entry is written

Every version has **one section**. Its heading is a level-2 heading with the version and the date of the release, and below it come these lists, in this order, each only when there is something to say:

```text
## 1.2.0 (2027-03-01)

### New
- One line for each new feature.

### Changed
- One line for each change of behaviour.

### Security
- One line for each security fix.

### Performance
- One line for each improvement of speed or memory.

### Update notes
- What to do when updating, for example a setting to check.
```

The heading must be exactly `## <version> (<yyyy-mm-dd>)` with a version such as `1.2.0` (no `-rc1` or other suffix). A list has one `- ` line for each item; a long item goes on in an indented line. The newest entry comes first. A test reads this page and fails when a hand edit breaks the shape, because a heading that does not parse is not found by the assistant.

## 0.1.0 (2026-12-01)

### New
- Pipelines of nodes (stages, agents, guards, Code, HTTP, GitHub, Postgres, Artifact, If and Repeat) that run on cards of a board, with versions, a draft and a published state.
- Actions: reusable definitions that a pipeline calls as a node.
- Agents with a choice of providers and models, tools, limits and a state of their own, and external agents that run in a sandbox.
- Guards that check a card at an event, such as entering a lane, and decide whether it goes on.
- The assistant in the application, with tools to read and to draft pipelines, actions, agents and guards; it never publishes.
- An MCP server with the board tools, and a REST API for the board.
- The handbook: tested chapters you can read in the repository, and the assistant reads it from the database after you update it in Personal > Assistant.

### Changed
- First release: there is no earlier version to compare with.

### Security
- Credentials are stored encrypted and appear in pipelines only as references like `${secret:NAME}`.
- Code and external agents run in a sandbox with their own limits.
- Outgoing requests of the application go through a check that refuses private and metadata addresses.

### Performance
- Runs and the board update through events instead of polling.

### Update notes
- This is the first version: there is nothing to migrate. Later entries name the steps of an update here.
