---
id: node-repeat
title: Repeat
summary: The short reference of the Repeat node, which runs a branch round after round until the branch leaves it or a limit is reached, with an example that ends by an If.
order: 870
since: 0.1.0
tags: [repeat, loop, rounds, limit, flow]
---

# Repeat

The **Repeat** node (group Flow) runs a branch round after round. It is built like [For Each](node-for-each.md), with one node, a branch and a connection back, but it has no list. It counts rounds. **It does not judge a result**: the condition that ends the loop is an ordinary [If](node-if.md) or [Switch](node-switch.md) in the branch, and whatever leaves the branch by another way than **Next round** ends the loop.

This page is the reference. [Lists and loops](lists-and-loops.md) teaches it with scenarios: a fixed number of rounds, until a condition holds, and stop when another round brings little.

## When to use it

- Use Repeat for "try again until it is good enough" or "ask again at most five times".
- Use [For Each](node-for-each.md) when the work is for the entries of a list.
- There is no endless loop: **Most rounds** is from 1 to 100, and a time limit and the step limit of the run come on top.

## Settings, ports and result

<!-- node-reference: repeat -->
Runs the branch that leaves by "Run round" again and again, until the branch leaves it by another way (an If, for example) or a limit is reached, and then goes on through "Limit reached". Lead the end of the branch back to the input "Next round". In the branch, ${loop.round} is the round (from 1) and ${loop.max_rounds} the most rounds.

Found in the + menu under Flow.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Most rounds | `max_rounds` | whole number, 1 to 100 | 5 | Core | The most rounds that run. The operator can set a lower limit (Settings \> Personal \> Execution); the lower one counts. |
| Progress measure | `metric` | text, up to 400 characters | empty | Optional | A reference that gives a number, read at the end of every round (empty - no progress rule, only the limits count). No secrets. May hold references. |
| Better is | `direction` | choice: Lower (`lower`), Higher (`higher`) | Lower | Optional | Which way is progress for the measure. The measure after round 1 is only the baseline. |
| Least gain | `min_improvement` | number, 0 to 1000000 | 1 | Optional | How much better than the round before a round must be to count as progress. The default is 1. |
| Patience | `patience` | whole number, 1 to 10 | 2 | Optional | How many rounds in a row without that gain are allowed. Then the node leaves by "Limit reached". |
| Longest time | `max_minutes` | whole number, 1 to 1440 | 60 | Optional | The most minutes the whole loop may take, checked between two rounds. |
| If the node fails | `on_failure` | choice: Stop the run (`fail`), Error output (`error_output`) | Stop the run | Optional | Stop the run ends the action as failed; Error output goes on through On Fail, which shows only then. A Repeat has no On Pass. |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.

**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Input | Start | `in` | always |
| Input | Next round (drawn at the bottom) | `next` | always |
| Output | Run round | `round` | always |
| Output | Limit reached | `limit` | always |
| Output | On Fail | `fail` | only when If the node fails is Error output (`error_output`) |

**Result**

- The node leaves an output and data that later nodes can refer to.
- Keys of its data that the editor suggests when you write a reference to it: `round`, `max_rounds`, `metrics` (a list), `stalled`, `stop_reason`. Which of them a run really leaves can depend on the settings; the text of the page says it per setting.
- If the node fails, its result carries a `reason` (text) and an `error_kind` (a short keyword from one list that all nodes share); the setting If the node fails decides whether the run stops or goes on.
<!-- /node-reference -->

## How it is wired

- **Start** (`in`) starts it, and **Run round** (`round`) leaves for the branch, round 1.
- The end of the branch is connected back to **Next round** (`next`), the small input on the bottom edge.
- **Limit reached** (`limit`) is the way out when a limit ends the loop. If it has no connection the node fails.
- In the branch, `${loop.round}` is the round from 1 and `${loop.max_rounds}` the most rounds.

## Step by step

1. Add **Repeat** from the group Flow and set **Most rounds** (5 by default).
2. Connect **Run round** to the first node of the branch and the end of the branch to **Next round**.
3. Put an **If** in the branch to end the loop early: its **Pass** leaves the loop (for example to the Output), its **Not pass** goes on to **Next round**.
4. Connect **Limit reached** to what should happen when the rounds run out.

## Example: stop in round two

The branch writes the round, then **Enough** asks whether the round is at least 2. If so, **Pass** leaves the loop. Otherwise **Not pass** leads back to **Next round**. **Most rounds** is 5, so the limit is not reached.

```text example=repeat-two
Trigger.out -> Again.in
Again.round -> Work.in
Work.pass -> Enough.in
Enough.pass -> Output.pass
Enough.not_pass -> Again.next
Again.limit -> Output.pass
```

```text setting=repeat-two.Work.fields
round = ${loop.round}
```

```text setting=repeat-two.Enough.conditions
all of
number | ${loop.round} | >= | 2
```

The last round that ran was round 2:

```text expected=repeat-two step=Work
{"round":"2"}
```

```text expected=repeat-two step=Enough
pass
```

## Typical mistakes

| What you see | Why | Cure |
|--------------|-----|------|
| `Repeat 'Again' stopped after 3 rounds without leaving through its condition (stop reason: max_rounds): the limit of 3 rounds is reached. Connect its output 'Limit reached' to go on from here` | The limit ended the loop and **Limit reached** has no connection. The kind is `limit_reached`. | Connect **Limit reached**. |
| The loop never leaves early | The condition in the branch never holds, or its **Pass** is not connected out of the loop. | Check the If in the step history; the limit is the safety net. |
| The run fails with a message about steps | Every visit of a node counts as a step. | Fewer nodes in the branch, or raise **Steps per execution**. |

## Limits

| Limit | Value |
|-------|-------|
| Rounds | **Most rounds** 1 to 100, default 5; the operator's **Rounds per Repeat** counts when it is lower |
| Time | **Longest time**, 60 minutes by default; the node leaves by **Limit reached** with `stop_reason` `time` |
| Progress | **Progress measure**, **Better is**, **Least gain** and **Patience** end a loop that stops getting better; `stop_reason` `no_progress` |

If the application restarts during a loop, the run ends with `Interrupted by restart`.

Related pages: [Lists and loops](lists-and-loops.md), [For Each](node-for-each.md), [If](node-if.md), [Timer](node-timer.md).
