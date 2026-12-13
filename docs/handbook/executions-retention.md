---
id: executions-retention
title: What is kept and for how long
summary: How many executions a card keeps by default, the retention rules of the page Executions, the Data storage limits that empty old outputs, what is never deleted and where each setting is.
order: 1760
since: 0.1.0
tags: [retention, rules, delete, data storage, keep, history, limits, cleaning, outputs]
---

# What is kept and for how long

Executions pile up: every start is one, with its steps and their outputs. Nothing is deleted by surprise. What a user can see is removed only by rules and limits the user knows and has set, and one default of the instance. This page lists them.

## The default: 50 per card

Without any setting of yours, a card keeps its **newest 50 executions**. When a new one is added or one finishes, the older finished ones beyond 50 are deleted with their steps. The number is a setting of the instance, `OPENARTIFACT_EXECUTION_HISTORY_DEFAULT_KEEP` (0 keeps everything, which makes the database grow with every run).

You can set your own number in **Settings > Personal**, tab **Data storage**, **Executions kept per artifact** (0 to 100,000; empty uses the instance's number; 0 keeps all).

Never deleted by any of this:

- a running, queued or waiting execution (it counts toward the number kept);
- the newest execution of a card, by the number kept (a rule you write can still match it);
- cards, their comments and their activity ([The activity of a card](execution-trace-activity.md)).
- the files of the Workbench you uploaded or persisted: they belong to the card, not to an execution ([The Workbench node](node-workbench.md), *Keeping a file when its execution is deleted*). The other files of the Workbench go with the execution that wrote them.

## Retention rules

The button **Retention** on the page **Executions** opens a list of rules. Each rule says: **if** conditions hold for a finished execution, **then** something happens to it. The dialog says: `The rules are checked whenever an execution starts or finishes and when you save. Deleting is for good, with the steps; a running execution is never touched, and a rule without conditions does nothing.`

A rule has a name (optional, up to 80 characters), a switch (a rule that is off stays stored and matches nothing), conditions and actions.

| Condition field | Operators | Value |
|-----------------|-----------|-------|
| **Status** | is, is not | Done, Failed, Stopped |
| **Pipeline** | is, is not, contains | a name (case is ignored) |
| **Started by** | is, is not | User, API, MCP, System |
| **Age** | is older than | a time since the start |
| **Position among the artifact's executions** | is beyond the newest | a number: keep the last N of every card |

Conditions form groups of **all** or **any**; a group may hold groups (4 levels at most, 50 conditions per rule, 20 rules).

| Action | What it does |
|--------|--------------|
| **Delete the execution** | Deletes the matching finished executions for good, with their steps. |
| **Notify** | Shows a short box that says the rule was executed, once for each time the rules are applied and it deleted something; it does not say how many. It needs **Delete the execution** in the same rule. |

Example: the rule `Delete the execution` **if** **Status** `is` Done **and** **Age** `is older than` 7 days keeps failures and stops for ever but cleans away old successes.

Under the conditions the dialog says how many executions match now (`3 executions match now: saving deletes them.`), and the button reads **Save and apply** or `Save and delete 3 executions`. Saving applies the rules that are on to everything that exists. Afterwards the page says `3 executions deleted by the rules` or `Rules saved`. A rule is refused with `Complete every condition (a value is missing).` until every condition has its value; with no rules the dialog says `No rules: nothing happens to executions automatically.` Nothing runs on a timer for the rules: they act when an execution starts or finishes, when you save, and during a cleaning pass (below).

## Data storage: empty the heavy part

The outputs of steps and their details (the prompts of an agent, its rounds, the run context) are what takes room. The tab **Data storage** of **Settings > Personal** limits them. Every field is empty by default, and empty changes nothing; a switch is off until you switch it on.

| Setting | Allowed | What it does |
|---------|---------|--------------|
| **Executions kept per artifact** | 0 to 100,000 | See above. |
| **Longest stored output of a step** | 1 to 960 Ki characters (default and most: the **Size of a value kept whole**, 960 by default) | Counted in Ki characters (1024 characters each). A longer output, and every long text of a step's details, is cut when stored; the cut is marked. A lower number saves disk space and cuts a whole value: it comes back cut after the run, a restart, a question or a handover, and the Execution tab says so. |
| **Longest stored output of an execution** | 1 to 1024 Ki characters (default and most: the **Size of a value kept whole** and 64, at least 1024) | The stored outputs of one execution that no later node maps, together; the oldest of them become a note when it is exceeded. An output a later node maps keeps its latest step whole. |
| **Empty step outputs after** | 1 to 36,500 days | Outputs and details of finished executions older than this are removed. The execution, its steps, their outcomes and reasons stay; each emptied step says so (`data_pruned`). |
| **Workbench after archive** | 1 to 36,500 days | Deletes the kept files of an archived card, also the ones you uploaded or persisted. |
| **Limit for the data of all executions** | 1 to 1,000,000 MiB | When all outputs, details and contexts together are larger, the oldest finished executions lose them until it fits. |
| **Clean automatically** | every 1 to 8,760 hours | Applies the limits and your rules every few hours and shrinks the write-ahead log. |
| **Warn when the database is larger than** | 1 to 10,000,000 MiB | Shows a hint when the database file is larger. |

A cleaning pass can be previewed and started by hand (**Preview**, **Clean now**, **Shrink database**); `Nothing to clean: no limit or rule of yours hits anything now.` is a good answer. A pass never deletes cards, comments or their history and never touches a running execution.

The two output limits are also frozen into an execution when it starts, like the run limits ([The queue and the limits of a run](executions-queue.md)).

## Who deleted it

An execution that a rule or a limit deleted leaves a trace in the activity of its card; the actor reads **Retention rule** (the rules of this page) or `storage limit` (the number kept per card, when you set it yourself). The page **Executions** also follows the deletion without a reload.

## Typical mistakes

| What you see | Cause and cure |
|--------------|----------------|
| An old failure is gone | The default of 50 per card, a rule or a limit deleted it. Raise **Executions kept per artifact** or add a rule that spares failures. |
| The outputs of an old step are gone, the step is there | **Empty step outputs after** or the data limit emptied it. It is meant: the outcome and reason stay. |
| `Notify needs the action that deletes: the rule is executed when it has deleted something.` | Add **Delete the execution** to the rule. |
| The rule matches too much | Read the preview before saving: it counts what saving deletes. |

## Related pages

- [Stop, rerun and delete](executions-control.md): delete by hand.
- [Passing data between nodes](passing-data-limits.md): the sizes a step output may have.
