---
id: guards-conditions
title: Conditions and facts
summary: Every fact a guard condition can test, the operators and value ranges of each, how groups and empty conditions work, how a missing fact behaves, and how the condition is written in words.
order: 1630
since: 0.1.0
tags: [guard, condition, facts, operators, runs, idle, elapsed, agent, lane, var]
---

# Conditions and facts

A guard fires when its **condition** holds. A condition is a small tree of tests. Each test compares one **fact** about the watched scope with a value. This page lists the facts. How often the facts are looked at is on [How a guard works in a run](guards-runs.md).

## The shape of a condition

- A **test** has a field (the fact), an operator and a value.
- A **group** says **All of these (AND)** or **Any of these (OR)** about the tests and groups in it.
- A group can hold groups, four levels deep at most. A rule has at most 50 tests: "groups are nested too deep (at most 4 levels)" and "at most 50 conditions in a rule" are the messages.
- A group with no test at all is **false**, and an empty inner group is left out of the group around it. A guard with no condition therefore **never fires**.
- A fact that does not exist makes every test on it **false**. An unknown never fires a guard. This matters for the agent facts, below.

Durations are written in the editor with a unit (hours, minutes, seconds) and stored in seconds. The value for a duration or a count must be a whole number.

## The operators

| Operator | Shown as | Meaning |
|----------|----------|---------|
| `at_least` | is at least | the fact is greater than or equal to the value |
| `below` | is below | the fact is less than the value |
| `equals` | is | the fact is exactly the value |
| `is`, `is_not` | is, is not | a word fact is one of the chosen values, or none of them |

Each field accepts only the operators in its row of the tables below. Another operator is refused: `runs: the operator 'is' does not fit; use at_least, below, equals`.

## Facts of the scope

These facts exist for every scope, from the moment it is entered.

| Field | Key | Operators | Range | What it is |
|-------|-----|-----------|-------|------------|
| Rounds of the scope | `runs` | at least, below, equals | 0 to 1,000,000 | How often the scope was entered in this run. A looping stage counts one per round. A pipeline is entered once. |
| Time in the scope | `elapsed` | at least, below | 0 to 30 days | Seconds since the scope was entered. |
| Time without progress | `idle` | at least, below | 0 to 30 days | Seconds since the last step of the run or the last [heartbeat](guards-runs.md), or since the scope was entered, whichever is later. |
| Errors (On Error) | `errors` | at least, below, equals | 0 to 1,000,000 | How many actions in the scope ended by **On Error**. |
| Passes (On Pass) | `passes` | at least, below, equals | 0 to 1,000,000 | How many actions in the scope ended by **On Pass**. |
| Last action | `last_status` | is, is not | passed, erred, none yet | How the last action in the scope ended. Stored as `pass`, `error` or `none`. |
| Times this guard fired | `guard.runs` | at least, below, equals | 0 to 1,000,000 | How often **this guard** fired on this scope in this run. |
| Cost | `cost` | at least, below | 0 to 1,000,000,000 | The cost that steps report, added up for the scope. It exists only when a step reports one, and no built-in node does today: a test on Cost never fires. |
| Result field | `var.NAME` | at least, below, equals | -1e12 to 1e12 | A number variable of the run, for example one that a Code node sets in its `vars`. `NAME` is lower case letters, digits and `_`, starting with a letter. A variable that is not a number does not exist as a fact. |

The counters are never reset inside a run. A new start is a new run with new counters. A called pipeline counts its own scopes per call.

## Facts about agents

These facts come from what the agents of the run have done so far. They exist **only once an agent has done something**: a run without an agent has none, and a test on one never fires there. They are kept in memory for the run and are lost at a restart.

| Field | Key | Operators | What it is |
|-------|-----|-----------|------------|
| Agent rounds | `agent.turns` | at least, below, equals | Requests the agents have made to their model. |
| Agent tool calls | `agent.tool_calls` | at least, below, equals | Tool calls made. |
| Failed tool calls | `agent.tool_errors` | at least, below, equals | Tool calls that failed. |
| Same call in a row | `agent.repeat` | at least, below, equals | How often the last call was made with the same tool and the same arguments, one after the other. |
| Same tool in a row | `agent.same_tool` | at least, below, equals | How often the last tool was called one after the other, whatever the arguments. |
| Same call in the run | `agent.repeat_total` | at least, below, equals | The highest number of identical calls (same tool, same arguments) in the whole run, with other calls in between. |
| Agent tokens | `agent.tokens` | at least, below, equals | Tokens the agents have used. |
| Agent idle time | `agent.idle` | at least, below | Seconds since an agent last started or finished a round or a call. |
| Time since tool call | `agent.since_tool_call` | at least, below | Seconds since a tool call last started or finished. It exists once a tool was called. |

Only a number is kept for the arguments, never the arguments themselves. Ten different web pages opened with one tool make `agent.same_tool` 10 and `agent.repeat` 1; the same page opened ten times in a row make `agent.repeat` 10.

## Facts about the board

| Field | Key | Operators | What it is |
|-------|-----|-----------|------------|
| Artifacts in lane | `lane.ID` | at least, below, equals | How many artifacts (cards) are in a lane. An empty lane has 0. |

The editor offers the lanes by title and stores the id of the lane, so a guard keeps working when the lane is renamed. Through the interface `lane.<id>` or `lane.<title>` is saved as the id. A lane that does not exist is refused: `Unknown lane 'Nope'. Lanes: Backlog, In Progress, Done`. The count is looked up only when a condition names a lane.

## How a firing is written

When a guard fires, the run says why in short words: "round 5", "round 8, 14 min without progress, 3 errors". It names the rounds, and then the time without progress and the time in the scope when they are at least a second, errors, a call repeated three times or more, failed tool calls and an agent quiet for a minute or more. For the question of **Ask the user**, each test that holds is written as a sentence with its fact and its limit:

```text result=condition-sentence
Rounds of the scope is 5 (limit: at least 5)
```

At most three tests are named, then "and N more".

## Examples

| You want to ... | Condition |
|-----------------|-----------|
| Stop a loop at the tenth round | Rounds of the scope is at least 10 |
| Notice a run that has made no progress for 15 minutes | Time without progress is at least 15 minutes |
| Stop a run that takes more than an hour | Time in the scope is at least 1 hour |
| Catch an agent that asks for the same file ten times | Same call in a row is at least 10 |
| Catch an agent that reads one file six times with other calls in between | Same call in the run is at least 6 |
| Notice too many failed tool calls | Failed tool calls is at least 5 |
| Notice an empty backlog | Artifacts in lane Backlog is 0 |
| Any of several | A group **Any of these (OR)** with the tests |

Related: [The guard editor](guards-editor.md), [Consequences](guards-consequences.md).
