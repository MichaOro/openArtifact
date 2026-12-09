---
id: node-switch
title: Switch
summary: Send the run one of many ways by a list of rules with named outputs and a fallback, know which rule wins, what happens when none holds, and what a rule that cannot be decided does.
order: 840
since: 0.1.0
tags: [switch, rules, case, else, fallback, branch, flow]
---

# Switch

The **Switch** node (group Flow) tries a list of **rules** one after the other and sends the run on by the output of the first rule that holds. Each rule is a group of conditions, the same as the [If](node-if.md) node has, and has an output of its own that you may give a name. When no rule holds, the **fallback** decides. It is the node for "if it is this, do that; if it is that, do something else; otherwise ...".

## When to use it

- Use Switch for several ways: a class of a ticket (`bug`, `question`, `idea`), a status, a priority, a kind of file, or a mix where each way looks at another value.
- Use [If](node-if.md) for two ways. Both nodes read their conditions the same way ([Conditions in detail](execution-nodes-conditions.md)): six typed kinds, groups that nest, dates, lists and objects.
- A rule has its own left values, so there is no one value for all rules: when every rule looks at the same thing, write that reference on the left of each.

## Settings, ports and result

<!-- node-reference: switch -->
Found in the + menu under Flow.

In a pipeline it goes between the actions of a stage and on the line between the stages.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Rules | `rules` | list of rules | preset (structured value) | Core | A list of rules, each with its own conditions (the same as the If node has) and an optional name for its output. The first rule that holds takes the run. |
| Fallback output | `fallback` | choice: None (`none`), Else output (`else`), Same as the output of a rule (`rule`) | None | Core | What happens when no rule holds. None: nothing leaves and the action ends here as passed. Else output: the node leaves by Else. Same as a rule: the node leaves by the output of that rule. |
| Rule of the fallback | `fallback_rule` | text, up to 8 characters | empty | Core | The id of the rule whose output takes what no rule holds (r1, r2, ...). Shown only when Fallback output is Same as the output of a rule (`rule`). |
| Name of the Else output | `fallback_name` | text, up to 80 characters | empty | Core | The name the Else output shows; empty shows Else. Shown only when Fallback output is Else output (`else`). |
| Case sensitive | `case_sensitive` | on or off | on | Core | Off: texts are compared without regard to upper and lower case. |
| If the node fails | `on_failure` | choice: Stop the run (`fail`), Error output (`error_output`) | Stop the run | Optional | Stop the run ends the action as failed; Error output goes on through On Fail. A rule that does not hold is not a failure: the next rule is tried, then the fallback. |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.

**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Input | Input | `in` | always |
| Output | Case 1 | `case_1` | only while the node has a rule at that place |
| Output | Case 2 | `case_2` | only while the node has a rule at that place |
| Output | Case 3 | `case_3` | only while the node has a rule at that place |
| Output | Case 4 | `case_4` | only while the node has a rule at that place |
| Output | Case 5 | `case_5` | only while the node has a rule at that place |
| Output | Case 6 | `case_6` | only while the node has a rule at that place |
| Output | Case 7 | `case_7` | only while the node has a rule at that place |
| Output | Case 8 | `case_8` | only while the node has a rule at that place |
| Output | Case 9 | `case_9` | only while the node has a rule at that place |
| Output | Case 10 | `case_10` | only while the node has a rule at that place |
| Output | Case 11 | `case_11` | only while the node has a rule at that place |
| Output | Case 12 | `case_12` | only while the node has a rule at that place |
| Output | Case 13 | `case_13` | only while the node has a rule at that place |
| Output | Case 14 | `case_14` | only while the node has a rule at that place |
| Output | Case 15 | `case_15` | only while the node has a rule at that place |
| Output | Case 16 | `case_16` | only while the node has a rule at that place |
| Output | Case 17 | `case_17` | only while the node has a rule at that place |
| Output | Case 18 | `case_18` | only while the node has a rule at that place |
| Output | Case 19 | `case_19` | only while the node has a rule at that place |
| Output | Case 20 | `case_20` | only while the node has a rule at that place |
| Output | Else | `else` | only when Fallback output is Else output (`else`) |
| Output | On Fail | `fail` | only when If the node fails is Error output (`error_output`) |

**Result**

- The node leaves an output and data that later nodes can refer to.
- If the node fails, its result carries a `reason` (text) and an `error_kind` (a short keyword from one list that all nodes share); the setting If the node fails decides whether the run stops or goes on.
<!-- /node-reference -->

## The rules in the editor

A double click opens the node window with the register **Rules**. It shows one card per rule:

- the **number** of the rule and the **name of its output** (empty: the output is called *Case 3* for the third rule),
- the **conditions** of the rule, edited like the conditions of an If node,
- the arrows that move the rule up or down, and a bin that removes it. A Switch keeps at least one rule.

**Add rule** adds a rule at the end; there are at most 20. On the right of the window stand the options (**Case sensitive**), **When no rule holds** (the fallback), the limits and what the outputs mean. **Done** saves everything; **Cancel** leaves the node as it was. The card on the canvas shows the names of the rules on its outputs, and its caption says how many rules there are and what happens when none holds: `3 rules · Else`.

An output is **the place of its rule**: the first rule has the output `case_1`, the second `case_2`, and so on, and the card shows only the outputs the node has. A connection belongs to the **rule**, not to the place. When you move a rule, its connection moves with it; when you remove a rule, its connection is removed; a new rule has none. A rule that you only rename keeps its connection.

## How a rule is chosen

1. The rules are tried in the order of the list. The **first** rule whose conditions hold decides; the rules after it are **not** looked at, so two rules that both would hold are not a problem (the first wins) and a reference in a later rule that cannot be read is no error.
2. Each rule is evaluated like the conditions of an If node: all or any of its conditions, nested groups, a type for every condition. A text that does not fit its type is an error of the node, never a quiet "no".
3. When no rule holds, the **fallback** decides (below).

Texts are compared with attention to upper and lower case. Switch **Case sensitive** off to compare without regard to case; it applies to the string conditions of all rules.

## When no rule holds: the fallback

The setting **Fallback output** has three values:

| Fallback | What happens | The output |
|----------|--------------|------------|
| **None** (the default) | Nothing leaves the node. The step passes with the note `No rule held and the fallback is None: the action ends here`, and the **action ends here as passed**; the pipeline goes on with its next step. | There is no output for it. |
| **Else output** | The node leaves by **Else**, which you may name (**Name of the Else output**). | **Else** is there only with this choice. |
| **Same as the output of a rule** | The node leaves by the output of the rule you choose. The step says that it was the fallback. | No output of its own. |

An action that ends at the Switch has no output of its own: it did not come to its Output node, so a later step that reads a value of that action finds nothing. If you need the action to carry on, choose **Else output** and connect it.

Not matching is not failing. A value that no rule holds is a normal answer, and the node passes.

## A rule that cannot be decided

A condition that cannot be decided (a text that is not a number, a reference that cannot be read, a tree that is not valid) is a failure of the node with the kind `invalid_input`. The reason names the rule and the condition, for example `Rule 2 (Medium): Condition items[0]: ...`. The setting **If the node fails** says what then happens: **Stop the run** ends the action as failed, **Error output** goes on by **On Fail**. The rules after the failed one are not tried.

## The result

The output text of the node is the name of the port it left by: `case_1`, `case_2`, ..., `else`, `none` (the fallback None) or the port of the rule the fallback takes. The data of the step hold:

| Field | Meaning |
|-------|---------|
| `data.matched` | The port of the rule that held, empty when none did. |
| `data.fallback` | When no rule held, which fallback took over: `none`, `else` or `rule`; empty otherwise. |
| `data.cases` | Every rule that was tried, in order, with its port, its name, its result (`true`, `false`, or empty for the rule that could not be decided) and the result of each of its conditions. |

## Step by step

1. Add a **Switch** node and connect the previous node to **Input**.
2. Open its window. In the first rule write the conditions, for example the string condition `${card.title}` equals `high`, and name its output, for example `High`.
3. Add a rule for each other way and name them.
4. Choose what happens when no rule holds: **None**, **Else output** or the output of a rule.
5. Connect each output to its own way. An output that was taken and has no connection is a dead end; the action fails (see the mistakes below).

## Example: three ways by the title

The title is compared with three rules: it equals `high` (rule *High*), it contains `med` (rule *Medium*) or it starts with `low` (rule *Low*). Everything else goes to **Else**.

```text example=switch-route
Trigger.out -> Pick.in
Pick.case_1 -> First.in
Pick.case_2 -> Second.in
Pick.case_3 -> Third.in
Pick.else -> Other.in
First.pass -> Output.pass
Second.pass -> Output.pass
Third.pass -> Output.pass
Other.pass -> Output.pass
```

```text setting=switch-route.Pick.rules
rule High
string | ${card.title} | equals | high
rule Medium
string | ${card.title} | contains | med
rule Low
string | ${card.title} | starts with | low
```

```text setting=switch-route.Pick.fallback
else
```

```text setting=switch-route.First.fields
way = high
```

```text setting=switch-route.Second.fields
way = medium
```

```text setting=switch-route.Third.fields
way = low
```

```text setting=switch-route.Other.fields
way = else
```

A card titled `high` leaves by the first output:

```text expected=switch-route step=Pick card=high
case_1
```

```text expected=switch-route step=First card=high
{"way":"high"}
```

A card titled `immediate` contains `med`, so it leaves by the second output:

```text expected=switch-route step=Pick card=immediate
case_2
```

```text expected=switch-route step=Second card=immediate
{"way":"medium"}
```

A card titled `lowest` starts with `low`:

```text expected=switch-route step=Pick card=lowest
case_3
```

```text expected=switch-route step=Third card=lowest
{"way":"low"}
```

A card titled `Medium` has a capital M, and the comparison attends to case, so no rule holds and the run leaves by **Else**:

```text expected=switch-route step=Pick card=Medium
else
```

```text expected=switch-route step=Other card=Medium
{"way":"else"}
```

## The Switch of an older version

Before the rules, the Switch compared one value with up to six cases. A node of that format is not converted, because the old comparison (numbers when both sides were numbers, text otherwise) has no typed equivalent that holds for every input. The node keeps its old settings, the check and the run refuse it with `Old Switch format is no longer supported: set the rules again`, and writing the rules in its window clears the old settings.

## Typical mistakes

| What you see | Why | Cure |
|--------------|-----|------|
| The run takes **Else** (or ends) although the value looks right | Upper and lower case differ, or there are other characters in the value. | Switch **Case sensitive** off, or check the value in the step. |
| The step says `No rule held and the fallback is None: the action ends here` | No rule held and the fallback is **None**. | Choose **Else output** and connect it, or add a rule. |
| `Rule 1: Condition items[0]: ...` as the reason of the Switch | A condition of that rule cannot be decided (a reference is not set, a text is no number). | Set the variable first, fix the value, or change the type of the condition. |
| The editor refuses a connection with `Case 3 is unused: add a rule first` | The node has fewer than three rules, so that output is not there. | Add the rule first. |
| `Old Switch format is no longer supported: set the rules again` | The node was made before the rules. | Open its window and write the rules. |
| `"Name" failed: else` | **Else** (or another output that was taken) has no connection. | Connect every output the node can leave by. |

## Limits

20 rules, 80 characters for the name of an output, and the limits of the conditions of the If node for the rest ([Conditions in detail](execution-nodes-conditions.md)). The node has no **Retry on fail** and no timeout: it only compares.

Related pages: [If](node-if.md), [Conditions in detail](execution-nodes-conditions.md), [Failures and their kinds](execution-nodes-failures.md).
