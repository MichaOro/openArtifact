---
id: node-switch
title: Switch
summary: Compare one value with up to six cases, take the first case that matches or the Else output, and know which operators the Switch has and what a value that cannot be read does.
order: 840
since: 0.1.0
tags: [switch, case, else, branch, operators, flow]
---

# Switch

The **Switch** node (group Flow) takes one value and compares it with up to six **cases**, one after the other. The run leaves by the output of the first case that matches, or by **Else** when none does. It is the node for "if it is this, do that; if it is that, do something else".

## When to use it

- Use Switch for one value with several ways: a priority (`high`, `medium`, `low`), a status, a kind of file.
- Use [If](node-if.md) for two ways, or when you need several conditions, a group of them, dates, lists or objects. The Switch compares plain texts; the conditions of the If have six typed kinds ([Conditions in detail](execution-nodes-conditions.md)).
- More than six cases: chain two Switch nodes, the second behind **Else** of the first.

## Settings, ports and result

<!-- node-reference: switch -->
Found in the + menu under Flow.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Value | `value` | text, up to 500 characters | empty | Core | Text, may hold ${node.NAME.output} or ${var.name}. May hold references. |
| Operator | `case_operator_1` | choice: `equals`, `not equals`, `contains`, `not contains`, `starts with`, `ends with`, `is empty`, `is not empty`, `greater than`, `less than`, `greater or equal`, `less or equal`, `is true`, `is false` | equals | Core | — |
| Compare with | `case_1` | text, up to 500 characters | empty | Core | Text, may hold ${node.NAME.output} or ${var.name}. Empty (and an operator that needs a value): the case is unused and its output is hidden. May hold references. |
| Operator | `case_operator_2` | choice: `equals`, `not equals`, `contains`, `not contains`, `starts with`, `ends with`, `is empty`, `is not empty`, `greater than`, `less than`, `greater or equal`, `less or equal`, `is true`, `is false` | equals | Core | — |
| Compare with | `case_2` | text, up to 500 characters | empty | Core | May hold references. |
| Operator | `case_operator_3` | choice: `equals`, `not equals`, `contains`, `not contains`, `starts with`, `ends with`, `is empty`, `is not empty`, `greater than`, `less than`, `greater or equal`, `less or equal`, `is true`, `is false` | equals | Core | — |
| Compare with | `case_3` | text, up to 500 characters | empty | Core | May hold references. |
| Operator | `case_operator_4` | choice: `equals`, `not equals`, `contains`, `not contains`, `starts with`, `ends with`, `is empty`, `is not empty`, `greater than`, `less than`, `greater or equal`, `less or equal`, `is true`, `is false` | equals | Core | — |
| Compare with | `case_4` | text, up to 500 characters | empty | Core | May hold references. |
| Operator | `case_operator_5` | choice: `equals`, `not equals`, `contains`, `not contains`, `starts with`, `ends with`, `is empty`, `is not empty`, `greater than`, `less than`, `greater or equal`, `less or equal`, `is true`, `is false` | equals | Core | — |
| Compare with | `case_5` | text, up to 500 characters | empty | Core | May hold references. |
| Operator | `case_operator_6` | choice: `equals`, `not equals`, `contains`, `not contains`, `starts with`, `ends with`, `is empty`, `is not empty`, `greater than`, `less than`, `greater or equal`, `less or equal`, `is true`, `is false` | equals | Core | — |
| Compare with | `case_6` | text, up to 500 characters | empty | Core | May hold references. |
| Case sensitive | `case_sensitive` | on or off | on | Core | Off: texts are compared without regard to upper and lower case. |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.

**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Input | Input | `in` | always |
| Output | Case 1 | `case_1` | only while the case has a value or an operator that needs none |
| Output | Case 2 | `case_2` | only while the case has a value or an operator that needs none |
| Output | Case 3 | `case_3` | only while the case has a value or an operator that needs none |
| Output | Case 4 | `case_4` | only while the case has a value or an operator that needs none |
| Output | Case 5 | `case_5` | only while the case has a value or an operator that needs none |
| Output | Case 6 | `case_6` | only while the case has a value or an operator that needs none |
| Output | Else | `else` | always |

**Result**

- The node leaves an output and data that later nodes can refer to.
<!-- /node-reference -->

The settings of the cases are listed once for every case, as **Case 1** to **Case 6**: an **Operator** and **Compare with**. The operators are `equals`, `not equals`, `contains`, `not contains`, `starts with`, `ends with`, `is empty`, `is not empty`, `greater than`, `less than`, `greater or equal`, `less or equal`, `is true` and `is false`.

## How a case is chosen

1. The **Value** is filled in (references are replaced) and trimmed of blanks.
2. The cases are tried in the order 1 to 6. The **first** case that matches decides; the cases after it are not looked at, so two cases that both match are not a problem and the lower number wins.
3. When no case matches, the run leaves by **Else**. **Else** is always there.
4. A case that is **unused** is skipped, and its output is hidden. A case is unused when its **Compare with** is empty and its operator needs a value. The operators `is empty`, `is not empty`, `is true` and `is false` need no value, so such a case is always in use.

How two sides are compared:

| Operator | Rule |
|----------|------|
| `equals`, `not equals` | As numbers when both sides are numbers (`10` equals `10.0`), otherwise as texts. |
| `contains`, `not contains`, `starts with`, `ends with` | As texts. |
| `greater than`, `less than`, `greater or equal`, `less or equal` | Both sides must be numbers. |
| `is true`, `is false` | The value must be `true` or `false`. |
| `is empty`, `is not empty` | Empty text, `null`, `[]` and `{}` are empty. |

Texts are compared with attention to upper and lower case. Switch **Case sensitive** off to compare without regard to case. A number is a sign, digits, a point and an optional exponent; unlike the If node, the Switch always reads a number with the point.

## Not matching is not failing

A value that matches no case is a normal answer: the node passes and leaves by **Else**. A value that cannot be **read or compared** is a failure with the kind `invalid_input`, and the node also leaves by **Else**: the Switch has no setting **If the node fails**, and **Else** is its only way for both. The step shows the failure, so you can tell them apart: `data.matched` is empty in both, but only a failure has a `reason`, and `${(Switch).error_kind}` is `invalid_input`.

## Step by step

1. Add a **Switch** node and connect the previous node to **Input**.
2. Write the **Value**, usually a reference such as `${card.title}` or `${var.level}`.
3. In **Case 1** choose an operator and write what to compare with. Open the next case only when you need it.
4. Connect each case to its own way, and **Else** to what should happen otherwise. The card shows the cases by their conditions, for example `> 10`, and its caption says how many cases are in use: `${card.title} · 2 cases`.

## Example: three ways by the title

The title is compared with two cases: it equals `high` (Case 1), or contains `med` (Case 2). Everything else goes to **Else**.

```text example=switch-route
Trigger.out -> Pick.in
Pick.case_1 -> First.in
Pick.case_2 -> Second.in
Pick.else -> Other.in
First.pass -> Output.pass
Second.pass -> Output.pass
Other.pass -> Output.pass
```

```text setting=switch-route.Pick.value
${card.title}
```

```text setting=switch-route.Pick.case_1
high
```

```text setting=switch-route.Pick.case_2
med
```

```text setting=switch-route.First.fields
way = case 1
```

```text setting=switch-route.Second.fields
way = case 2
```

```text setting=switch-route.Other.fields
way = else
```

Case 2 uses the operator `contains`. A card titled `high` leaves by **Case 1**:

```text expected=switch-route step=Pick card=high
case_1
```

```text expected=switch-route step=First card=high
{"way":"case 1"}
```

A card titled `immediate` contains `med`, so it leaves by **Case 2**:

```text expected=switch-route step=Pick card=immediate
case_2
```

```text expected=switch-route step=Second card=immediate
{"way":"case 2"}
```

A card titled `Medium` has a capital M, and the comparison attends to case, so nothing matches and the run leaves by **Else**:

```text expected=switch-route step=Pick card=Medium
else
```

```text expected=switch-route step=Other card=Medium
{"way":"else"}
```

## Typical mistakes

| What you see | Why | Cure |
|--------------|-----|------|
| The run takes **Else** although the value looks right | Upper and lower case differ, or there are other characters in the value. | Switch **Case sensitive** off, or check the value in the step. |
| `${var.nope}: variable 'nope' is not set` as the reason of the Switch, and the run goes by **Else** | The value is a reference that cannot be read. | Set the variable first; the Switch cannot stop the run itself. |
| `Case 1: both sides must be numbers for greater than` | A number operator got a text. | Use an operator for texts, or fix the value. |
| `Case 1: the value is not true or false` | `is true` or `is false` got another text. | Compare with `equals`, or make the value `true` or `false`. |
| A case has no output, or the editor refuses a connection with `Case 1 is unused: give it a value first` | Its **Compare with** is empty, so the case is unused and its output is hidden. | Write a value, or choose an operator that needs none. |
| `"Name" failed: else` | **Else** (or another used output) has no connection. | Connect every output the node can leave by. |

## Limits

Six cases, 500 characters for the value and for each case. The node has no **Retry on fail** and no timeout: it only compares.

Related pages: [If](node-if.md), [Conditions in detail](execution-nodes-conditions.md), [Failures and their kinds](execution-nodes-failures.md).
