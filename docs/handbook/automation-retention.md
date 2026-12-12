---
id: automation-retention
title: Retention rules
summary: How to make finished executions delete themselves with retention rules, which conditions and actions exist, when the rules are applied, the related storage settings and the messages.
order: 1670
since: 0.1.0
tags: [retention, rules, executions, delete, cleanup, data storage]
---

# Retention rules

Every start of a card makes an **execution**, and executions pile up. **Retention rules** delete the finished ones that you no longer need, by themselves. A rule says: **if** conditions hold for a finished execution, **then** delete it (and, if you like, tell you). They work on executions only. They never start anything.

A running execution is never deleted. Deleting is for good, and it takes the steps of the execution with it.

## Where

On the page **Executions**, the button **Retention** opens the window **Retention**. It has two views: the list of rules, and one rule in the rule builder (the title becomes "Retention – NAME", and a back button returns to the list). The list shows, for each rule, its name, a switch and a line about what it does. **Add rule** adds one. A list with no rules says "No rules: nothing happens to executions automatically." and a list with all switched off says "All rules are off: nothing happens to executions automatically."

**Save and apply** stores the rules and applies the rules that are switched on to what exists. Before you press it, the window tells you how many executions match: "2 executions match now: saving deletes them." It also says how many each rule matches. The button then reads "Save and delete 2".

## A rule

| Part | What it is |
|------|------------|
| Name | Optional, at most 80 characters. A rule with no name is called "Rule N" by its place in the list. |
| Switch | A rule that is off stays stored and matches nothing. |
| **If** | A condition built as in a [guard](guards-conditions.md): tests, groups with **All of these (AND)** or **Any of these (OR)**, four levels deep, at most 50 tests. |
| **Then** | **Delete the execution**, and **Notify**. Notify needs the delete action. |

At most 20 rules. A group with no test matches nothing, so an empty rule deletes nothing.

### The conditions

| Field | Key | Operators | Value |
|-------|-----|-----------|-------|
| Status | `status` | is, is not | Done, Failed, Stopped. Not Running: a running execution is never a target. |
| Pipeline | `pipeline` | is, is not, contains | a name, 1 to 120 characters, case ignored. `%` and `_` are plain characters. |
| Started by | `started_by` | is, is not | User, API, MCP, System. |
| Age | `age` | is older than | a time of at least 60 seconds and at most 10 years, in days, hours or minutes. Counted from the start of the execution. |
| Position among the artifact's executions | `position` | is beyond the newest | a number from 1 to 100,000. "Keep the newest N of each card." |

### The action Notify

Since 0.6.0, **Notify** shows a green box `Rule "NAME" was executed` when the rule has deleted something. It says neither how many nor which. Without **Delete the execution** a rule is never executed, so the rule is refused: `Notify needs another action that is carried out: delete the executions (a rule that deletes nothing is never executed)`.

## When the rules are applied

- When an execution is **added** (a start) or **finishes**.
- When you **save** the rules.
- On the **clean-up**, if you switch on **Clean automatically** (below).

The rules themselves have no timer. A page of executions that you only look at never deletes anything.

## Example

Keep the five newest executions of every card, and delete the failed ones older than a week:

```json rule=keep-five
{"rules": [
  {"name": "Keep five", "when": {"type": "group", "mode": "all", "items": [{"type": "condition", "field": "position", "op": "beyond", "value": 5}]}},
  {"name": "Old failures", "when": {"type": "group", "mode": "all", "items": [
    {"type": "condition", "field": "status", "op": "is", "value": ["failed"]},
    {"type": "condition", "field": "age", "op": "older_than", "value": 604800}]}}
]}
```

A rule without an `action` deletes. The first rule keeps the newest five executions of every card and deletes the rest. The second deletes failed executions that started more than seven days ago. A card with ten executions loses five at the first save. When the two rules match the same execution, it is deleted once.

## The storage settings next to them

**Settings > Personal > Data storage** has limits of the same kind. Each is off, or at its default, until you set it:

| Setting | What it does | Default |
|---------|--------------|---------|
| Executions kept per artifact | The newest executions of each card stay, older ones are deleted with their steps. 0 to 100,000; `0` keeps all. | the operator's number (50) |
| Longest stored output of a step | A longer output is cut when stored, and the cut is marked. 1 to 960 Ki characters; the most follows the **Size of a value kept whole** (Settings > Personal > Execution). | 960 Ki characters |
| Longest stored output of an execution | The stored outputs of one execution that no later node maps, together; the oldest of them become a note when it is exceeded. 1 to 1,024 Ki characters; the most is the size of a value kept whole and 64. | 1,024 Ki characters |
| Empty step outputs after | Outputs and details of finished executions older than this many days are removed; the executions, steps and results stay. 1 to 36,500. | off |
| Workbench after archive | The kept files of a card are deleted this many days after the card is archived. 1 to 36,500. | off |
| Limit for the data of all executions | When all outputs, details and contexts together exceed it, the oldest finished executions lose them. 1 to 1,000,000 MiB. | off |
| Clean automatically | Applies the limits above and your retention rules every N hours (1 to 8,760) and shrinks the write-ahead log. Deletes nothing for which you set no limit. | off |
| Warn when the database is larger than | Shows a hint on the Database tab when the file is larger. 1 to 10,000,000 MiB. | off |

## Messages

| Message | Cause | Cure |
|---------|-------|------|
| `status: 'running' is not one of done, failed, stopped (a running execution is never deleted)` | A rule names the status Running. | Use Done, Failed or Stopped. |
| `age: give seconds, 60 (a minute) or more` | An age shorter than a minute. | Use at least a minute. |
| `position: give how many of the newest to keep, 1 to 100000` | Position 0 or too large. | Give a number in the range. |
| `unknown action 'explode': use delete, notify` | An action that does not exist (the interface). | Use delete or notify. |
| `List should have at most 20 items after validation, not 21` | More than 20 rules. | Join rules with **Any of these (OR)**. |
| `groups are nested too deep (at most 4 levels)` and `at most 50 conditions in a rule` | The condition is too large. | Make it smaller. |
| `Complete every condition (a value is missing).` | A test has no value. | Fill it. |
| `The rules could not be saved. Please try again.` | The save failed. | Try again. |

Related: [Card rules](automation-card-rules.md), [Notifications and limits](automation-notifications.md).
