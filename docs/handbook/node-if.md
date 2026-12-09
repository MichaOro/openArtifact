---
id: node-if
title: If
summary: Send the run one of two ways by a group of conditions, with the exact meaning of Pass, Not pass and a failure, and a worked example with both branches.
order: 830
since: 0.1.0
tags: [if, condition, branch, pass, not pass, flow]
---

# If

The **If** node (group Flow) looks at one or more conditions and sends the run on by one of two outputs: **Pass** when the conditions hold, **Not pass** when they do not. Nothing else is changed; the node only chooses a way. The conditions themselves, with every type and operator, are on [Conditions in detail](execution-nodes-conditions.md). The tree of conditions exists since 0.3.0; earlier versions had five fixed rows.

## When to use it

- Use If when there are two ways on: urgent or not, empty or not, enough rounds or not.
- Use [Switch](node-switch.md) when the run has more than two ways (up to 20 rules, each with an output you may name, and a fallback).
- To end a loop, put an If in the branch of a [Repeat](node-repeat.md).
- To go on after a failure, you do not need an If: use the setting **If the node fails** ([When a node or an action fails](actions-failures.md)). Use an If only to tell kinds of failure apart ([Failures and their kinds](execution-nodes-failures.md)).

## Settings, ports and result

<!-- node-reference: if -->
Found in the + menu under Flow.

In a pipeline it goes between the actions of a stage and on the line between the stages.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Conditions | `conditions` | conditions | preset (structured value) | Core | Nested groups of conditions (all or any); each has a type, an operator of that type and two values that may hold references. The type converts the text. |
| Case sensitive | `case_sensitive` | on or off | on | Core | Off: texts are compared without regard to upper and lower case. |
| If the node fails | `on_failure` | choice: Stop the run (`fail`), Error output (`error_output`) | Stop the run | Optional | Stop the run ends the action as failed; Error output goes on through On Fail. A condition that is not met is not a failure: it leaves by Not pass. |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.

**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Input | Input | `in` | always |
| Output | Pass | `pass` | always |
| Output | Not pass | `not_pass` | always |
| Output | On Fail | `fail` | only when If the node fails is Error output (`error_output`) |

**Result**

- The node leaves an output and data that later nodes can refer to.
- If the node fails, its result carries a `reason` (text) and an `error_kind` (a short keyword from one list that all nodes share); the setting If the node fails decides whether the run stops or goes on.
<!-- /node-reference -->

## Pass, Not pass and a failure

| What happened | The node | Leaves by |
|---------------|----------|-----------|
| The conditions hold | passes | **Pass** |
| The conditions do not hold | passes, this is an answer, not a failure | **Not pass** |
| A condition cannot be decided (a text is not a number, a reference cannot be read, the tree is not valid) | fails with the kind `invalid_input` | the setting **If the node fails**: **Stop the run** ends the action as failed, **Error output** goes on by **On Fail** |

The output text of the node is the name of the port it left by, `pass` or `not_pass`, and `data.condition` is `true` or `false`. `data.conditions` lists every condition with its two values as they were after the references were filled in, its result and its error. Both ports should be connected: an output with no connection is a dead end, and the action fails with `"Name" failed: not_pass` (the name of your action, then what the last node said).

## In a pipeline

An If may stand between the actions of a stage ([The nodes of a pipeline](pipelines-nodes.md)) and on the line between the stages. Inside a stage, add it with the `+` in the header of the stage, connect an action's **On Pass** to its **Input**, and lead **Pass** and **Not pass** to actions of the same stage or to the End of the stage. Between the stages, add it with the `+` menu of the editor, connect the end of a stage (or the Next of the Trigger) to its **Input**, and lead **Pass** and **Not pass** to the **Start** of a stage, to a Pipeline node, to another If or Switch, or to the Complete. A condition may read what an earlier action made, as `${node:ID.data.NAME}` of an action that declares that output. Only the chosen way runs. An output the run leaves by must be connected: otherwise the run ends as failed with `"Name": the port "Not pass" has no connection`. The way the run goes between the stages is in [The way through a pipeline](pipelines-order.md).

## Step by step

1. Add an **If** node from the group Flow and connect the previous node to its **Input**.
2. Open the settings. Under **Conditions** the first condition is ready: choose its type, write the left value (type `${` to pick a reference), choose the operator and write the right value.
3. Add more conditions or groups with **Add condition** and **Add group**. A group is **All of these (AND)** or **Any of these (OR)**.
4. Leave **Case sensitive** on to treat `Urgent` and `urgent` as different (it applies to String conditions).
5. Connect **Pass** to what happens when the conditions hold, and **Not pass** to the other way. Both may lead to the same node later on.

The caption of the card shows the first condition and how many more there are, for example `${card.title} contains urgent (+1)`.

## Example: urgent cards first

The card title decides. A title that contains `urgent`, in any case, goes by **Pass** to **Urgent**; every other title goes by **Not pass** to **Normal**.

```text example=if-route
Trigger.out -> Check.in
Check.pass -> Urgent.in
Check.not_pass -> Normal.in
Urgent.pass -> Output.pass
Normal.pass -> Output.pass
```

```text setting=if-route.Check.conditions
all of
string | ${card.title} | contains | urgent
```

```text setting=if-route.Urgent.fields
way = first
```

```text setting=if-route.Normal.fields
way = later
```

Case sensitive is switched off for this node. Started on a card titled `Urgent: fix the login`:

```text expected=if-route step=Check card="Urgent: fix the login"
pass
```

```text expected=if-route step=Urgent card="Urgent: fix the login"
{"way":"first"}
```

Started on a card titled `Write the notes`, the step **Check** leaves by **Not pass** and **Normal** runs:

```text expected=if-route step=Check card="Write the notes"
not_pass
```

```text expected=if-route step=Normal card="Write the notes"
{"way":"later"}
```

## Typical mistakes

| What you see | Why | Cure |
|--------------|-----|------|
| `"Name" failed: not_pass` (or `pass`) | The output you left by has no connection. | Connect both **Pass** and **Not pass**. |
| `Condition items[0]: left value 'abc' is not a number` | A Number condition got a text. | Fill in a number, or use a String condition. |
| `Condition items[0]: left value is empty (an empty value is not a number)` | A reference gave an empty text. | Check the node that should have written it, or test `is empty` first. |
| `Condition items[0]: ${var.level}: variable 'level' is not set` | A reference could not be read. | Set the variable before the If, see [Variables and references](variables-and-references.md). |
| `old If format is no longer supported: set the conditions again` | The node still holds the five rows of before 0.3.0. | Open the node and write the conditions again. |

The first line of the table is the exact note of the action; the others are the reason of the step of the If.

## Limits

At most 200 conditions, 10 levels of groups and 500 characters in one text ([Conditions in detail](execution-nodes-conditions.md)). The node has no **Retry on fail**: it does not talk to anything outside the run, and the same texts give the same answer again.

Related pages: [Switch](node-switch.md), [Repeat](node-repeat.md), [Failures and their kinds](execution-nodes-failures.md), [When a node or an action fails](actions-failures.md).
