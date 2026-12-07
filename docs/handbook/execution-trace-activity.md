---
id: execution-trace-activity
title: The activity of a card and the change log of a definition
summary: What the History tab of a card records besides its executions, what the Changes tab of a pipeline, action, guard or agent records, who is named for a change and through which channel, the filters, the limits and the interfaces.
order: 1830
since: 0.1.0
tags: [activity, history, changes, change log, channel, actor, filters]
---

# The activity of a card and the change log of a definition

The steps of an execution say what a run did. Two other records say what **people, programs and rules** did: the **activity** of a card and the **change log** of a definition. Both answer "who changed this, and when" and both name the channel the change came through.

## The activity of a card

Open a card and its tab **History**. It shows one timeline, newest first, that mixes the executions of the card with what changed on it. The chips above it filter the timeline: **All**, **Comments**, **Executions** and **Changes**. Ten entries are shown; `Show 12 older entries` shows the rest and `Show fewer` folds them again. The entry that says the card was created stays at the bottom.

An entry has a time, a name (who did it) and a sentence. The sentences:

| Entry | Sentence |
|-------|----------|
| created | `created this artifact in Backlog` |
| moved | `moved it from Backlog to Done` |
| status | `changed the status from Open to Blocked` |
| labels | `put the label "bug" on the card` / `took the label "bug" off the card` |
| title, text | `renamed it from "A" to "B"`, `changed the description` |
| parent | `set the parent to ...`, `changed the parent from ... to ...`, `removed the parent ...` |
| field | `set Priority to "high"`, `cleared Priority` |
| pipeline, stage, action | `assigned the pipeline ...`, `set the stage to ...`, `set the action to ...`, `removed the pipeline` |
| pin, archive | `pinned it`, `unpinned it`, `moved it to the archive`, `took it out of the archive` |
| comment | `commented: the first words` (never the whole text) and `deleted a comment` |
| deleted executions | `deleted execution #N`, or `deleted 3 executions (#N–#M)`: one entry for each delete action |
| a guard fired | `fired at SCOPE: the run went on (FACTS)` and its outcome |
| a rule did not move the card | `did not move the card to Done: a run is working on it` |
| the end of a run failed to archive or delete | `did not archive the card when the run ended: REASON` |

Executions that still exist are rows of their own in the timeline (open one to see its steps) and are **not repeated** as entries. Only the deletion of an execution leaves an entry, because the row is gone.

### Who is named

| Who | Where it comes from |
|-----|--------------------|
| `You` | A change in the browser. |
| the name of a token | A program with a managed access token writes under that token's name; the administrative token may name an author. The channel is `api`. |
| `MCP` | An MCP client. |
| `Run` and a node name | A node of a run, for example an Artifact node that wrote a comment or changed the card. |
| the name of a guard, `Card rule`, `Lane rule`, `Retention rule`, `Operator guard` | Rules and guards of the application: the actor is the system, named after the rule. |
| `storage limit` | A delete by **Executions kept per artifact** ([What is kept and for how long](executions-retention.md)). |
| `Someone` | An old entry of a delete whose author was not recorded. |

The channel comes from how the request was authenticated, never from what a caller claims; only the administrative token may name an author.

### Limits and data

At most **500 entries per card** are kept; a newer one pushes the oldest out. A shown value is cut to 80 characters. The text of a comment is never in the activity. Cards, comments and their activity are never deleted by retention or by data storage limits.

`GET /api/tasks/ID/activity` (and `GET /api/v1/artifacts/ID/activity`) returns the entries newest first, with `kind`, `actor_kind`, `actor_name`, `execution_id`, `data` and `created_at`; `limit` is 1 to 200 (50 by default) and `next` is the `before` cursor of the next, older page.

## The change log of a definition

A pipeline, an action definition, a guard and an agent each have a tab **Changes** next to **Versions** (in the panel of the list page, [The pipelines page](pipelines-page.md), [The list of actions](actions-list.md), [Agent definitions](agents-definitions.md)). It lists what was changed in that definition, newest first, and who did it, with the time. An open pipeline editor follows it live.

| Entry | Sentence |
|-------|----------|
| created | `created it` |
| renamed | `renamed it from "A" to "B"` |
| draft | `changed the draft: description` (settings of the definition, names only) |
| node added, changed, removed | `added Fill`, `changed Fill`, `removed Fill` (up to five names, then `…`) |
| connection added, removed | `connected Trigger, Fill`, `disconnected Trigger, Fill` |
| published | `published version 3` |

Other kinds the definitions write, such as discarding a draft or switching a guard on or off, appear as the kind written out, with the names if there are any, for example `settings changed: description`. The list opens with 50 entries; **Load older** reads more. An empty log says `No changes recorded yet.`; a failure says `The changes could not be loaded.`

### Who made the change

The entry names the actor as in the activity, and the channel is one of `user` (the browser), `api`, `mcp`, `run`, `system` or `assistant`. A change the **assistant** made is marked `Made by the assistant` and carries the name `Assistant`. A version also says through which channel it was published (`Published by User`, `Published by API`).

### Limits and what is never in it

The entry holds **names**: of nodes, fields, settings, version numbers. It never holds a value, a long text or a secret: every text is cut to 80 characters, a list to 50 items, a nesting to three levels, and the value under a key that names a secret (`secret`, `password`, `token`, `api_key`, `authorization`, `credential`, `private_key`) is shown as `***`. At most **500 entries per definition** are kept. The entries of a deleted definition stay, and `GET /api/pipelines/ID/changes` (also for `actions`, `guards` and `agents`) still answers for its id.

## Related pages

- [Board and cards](board-and-cards.md): the History tab in the card window.
- [What the trace keeps and hides](execution-trace-limits.md).
