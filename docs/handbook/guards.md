---
id: guards
title: Guards and automation
summary: What a guard is, how it differs from the other automatic parts of the product (card rules, retention rules, notifications, run limits), which pages explain them, and where to look first.
order: 1600
since: 0.1.0
tags: [guard, automation, rules, retention, notification, limits, chapter]
---

# Guards and automation

Most of what OpenArtifact does, it does because you started it. A few things happen by themselves. This chapter lists all of them and says what each one can and cannot do:

- **Guards** watch a run while it goes and step in: they pause it, abort it, ask you, tell you, or run a small action of their own.
- **Card rules** (rules of a lane and of the board) change how cards look and where they are: colour, marks, status, labels, moving, archiving, deleting an archived card.
- **Retention rules** delete finished executions that you no longer need.
- **Notifications** are short boxes on the open page.
- **Limits** stop a run that does not come to an end and hold back starts beyond a number.

The first part of the chapter is about guards, the rest about the other automatic parts. A guard is not a rule of the board and not the guard of outgoing requests: see "Three things called a guard or a rule" below.

## The words of this chapter

| Word | What it is |
|------|-----------|
| Guard | A watcher. It is **defined** once in the library, **attached** to a place of a pipeline or of an action definition, and it acts only while a run is in that place. |
| Scope | The place a guard watches: a pipeline, a stage, an action, a whole action definition or one node of an action definition. |
| Event | A moment in a scope that a guard can wait for: entered, an action passed, an action erred, left, the run fails. |
| Interval | The other way to fire a guard: it looks at the scope every few seconds while the scope runs. |
| Fact | A number or a word that describes the scope right now, for example the rounds it had or the time without progress. A condition tests facts. |
| Condition | A tree of tests over facts (all of them, or any of them). A guard fires when its condition holds. |
| Consequence | What a guard does when it fires: pause, abort, continue (only record), run its own action, notify, ask the user. |
| Firing | One time a guard fired. It is recorded with the facts that made it fire. |
| Rule | A "when this holds, then do that" line of the board, of a lane or of the retention. Rules are not guards. |

## Three things called a guard or a rule

| It is called | What it is | Page |
|--------------|-----------|------|
| A guard (this chapter) | A watcher of a running pipeline. It never starts a pipeline. | [What a guard is](guards-basics.md) |
| A rule of a lane, of the board or of the retention | A line that works on cards or on finished executions. It never starts a pipeline. | [Card rules](automation-card-rules.md), [Retention rules](automation-retention.md) |
| The guard of outgoing requests | The check that the HTTP request, GitHub and Postgres nodes make before they connect. It has nothing to do with the guards of a run. | [The guard of outgoing requests](integration-nodes-outgoing-guard.md) |

## The pages of this chapter

- [What a guard is](guards-basics.md): scopes, events, the library, draft and published, attaching, the shield.
- [The guard editor](guards-editor.md): the library page, every field of the editor, saving, publishing, versions, preview.
- [The inputs of a guard's action](guards-inputs.md): how a guard hands its action values from the run it watches: declared on the action's Trigger, mapped where the guard is attached, what the checks say, and a worked example of a guard on an If node.
- [Conditions and facts](guards-conditions.md): every fact a condition can test, the operators, groups and limits.
- [Consequences](guards-consequences.md): what each consequence does, the guard's own action, asking the user, notifying.
- [How a guard works in a run](guards-runs.md): counters, intervals, escalation, caps, what a run shows, the heartbeat.
- [Guard messages and limits](guards-mistakes.md): the messages with their cures, the limits.
- [Card rules](automation-card-rules.md): the rules of a lane and of the board.
- [Retention rules](automation-retention.md): which finished executions are deleted by themselves.
- [Notifications and limits](automation-notifications.md): the boxes on the page, run limits, the queue and what does not exist.

## I want to ...

| I want to ... | Page and section |
|---------------|------------------|
| Stop a run that loops for ever | [What a guard is](guards-basics.md), section "A first guard"; [Consequences](guards-consequences.md) |
| Pause a run that makes no progress | [Conditions and facts](guards-conditions.md), fact "Time without progress"; [How a guard works in a run](guards-runs.md), section "Intervals" |
| Be asked before a run goes on | [Consequences](guards-consequences.md), section "Ask the user" |
| Be told that a guard fired | [Consequences](guards-consequences.md), section "Notify" |
| Let a small action judge the run | [Consequences](guards-consequences.md), section "Run the guard's action" |
| Attach a guard to a stage, an action or a node | [What a guard is](guards-basics.md), section "Attach a guard" |
| Change a guard without touching running executions | [The guard editor](guards-editor.md), section "Draft and published versions" |
| See what a guard did in a run | [How a guard works in a run](guards-runs.md), section "What a run shows" |
| Colour, archive or move cards by themselves | [Card rules](automation-card-rules.md) |
| Delete old executions by themselves | [Retention rules](automation-retention.md) |
| Know what a rule or a guard cannot do | [Notifications and limits](automation-notifications.md), section "What does not exist" |
| Understand a message | [Guard messages and limits](guards-mistakes.md) |

Related: [Guard actions](actions-guard-actions.md) (the actions a guard runs), [Starting a pipeline](pipelines-starting.md) (what starts a run), [Board and cards](board-and-cards.md).
