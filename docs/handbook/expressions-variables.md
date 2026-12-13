---
id: expressions-variables
title: Variables
summary: Which nodes set variables, how long a variable lives and who sees it (action, pipeline, loop), how a value is typed when it is stored and how it reads back as text or as a typed value, and what happens when a node that sets variables fails.
order: 1440
since: 0.1.0
tags: [variables, var, scope, types, edit fields, loop, run context]
---

# Variables

A **variable** is a name with a value that lives as long as the execution. A node sets it, any later node reads it as `${var.NAME}` ([The syntax of a reference](expressions-syntax.md)). The basics are on [Variables and references](variables-and-references.md); the three modes of the node that sets most variables are on [Edit Fields in three modes](edit-fields.md). This page is about scope and types.

## Who sets a variable

| Node | How |
|------|-----|
| Edit Fields | One variable for each row (Mapping), each top-level key (JSON) or the one named text (Markdown). |
| Execute Command | The last line of its output, `{"ok": true, "vars": {...}}`. Its setting **Sets variables** names them for the editor's suggestions. |

Besides, a guard that runs its own action gives that action the guard values `guard_name`, `guard_runs` and the others ([Consequences](guards-consequences.md)), in a copy of the run's variables that the run does not keep. In an action for guards the check does not warn about them.

No other node sets a variable. A **Code** node cannot: a result with the key `vars` fails with `The result of the script does not fit: 'result' has the unknown key 'vars': only output, data and files are known`. A Code node hands values on in `data`, and the next node reads `${node:Make.data.key}`.

A name is lowercase letters, digits and `_`, starts with a letter and has at most 64 characters. One node sets at most 100 variables, all variables of the execution together hold 32 KiB, and a value may be nested at most 3 levels.

## Scope

There is one set of variables for the whole execution. It is not divided by action, stage or pipeline.

- **Action and pipeline.** A variable set in one action is read by every node that runs after it, in the same action, in the next action of the stage and in later stages. The name is the whole address, so two actions that both set `x` write the same variable: the later one wins.
- **Loop.** A node in the branch of a For Each or a Repeat may set a variable. It stays after the loop, with the value of the last item or round. `${loop.item}` and the other `loop` references are **not** variables; they exist only in the branch.
- **Inputs.** The inputs of an action are not variables. `${input.NAME}` is read inside the action that was given it and nowhere else.
- **A new start.** A new execution starts with no variables. Nothing is kept from the last one; to keep a value for later, write it to a field of the card ([Passing data between nodes](passing-data.md)).

Build `Trigger -> Names -> Each -> Mark -> Each (next)` and, after **Done**, `After`. **Mark** is an Edit Fields node inside the branch, **After** one behind the loop:

```text example=loop-vars
Trigger.out -> Names.in
Names.pass -> Each.in
Each.each -> Mark.in
Mark.pass -> Each.next
Each.done -> After.in
After.pass -> Output.pass
```

```text setting=loop-vars.Names.source
["Anna", "Ben"]
```

```text setting=loop-vars.Each.list
${node:Names.data.items}
```

```text setting=loop-vars.Mark.fields
last = ${loop.item}
```

```text setting=loop-vars.After.fields
seen = ${var.last}
```

```text expected=loop-vars step=After
{"seen":"Ben"}
```

### A node that fails sets nothing

The variables of a node are stored only when the node passes. If the node fails, even with **If the node fails** set to `Continue`, none of its variables exist, including those of rows before the one that failed. A later `${var.a}` then fails with `variable 'a' is not set`. Set the variables in a node that cannot fail halfway, or read them with care after a `Continue`.

## Types

A variable has a type: text, number, `true` or `false`, `null`, a list or an object. The type is fixed when the variable is stored.

| Where it is stored | The type |
|--------------------|----------|
| A Mapping row with a type (`name: type = value`) | `string`, `number`, `boolean` or `json` as the row says; a value that does not fit fails the node. |
| A Mapping row without a type | Text. With the setting **Value types** `detect`, a value that is a number, `true`, `false`, `null`, a JSON list or a JSON object becomes that; anything else, a quoted JSON text included, stays text. |
| A key of the JSON mode | The type the JSON gives it. A reference inside a text value is filled in and the value stays a text. |
| The Markdown mode | Text. |

How it is **read** depends on who reads it. A reference always gives text: a number is `5`, a boolean `true`, a list or an object compact JSON. A script reads the same variable typed, in `context["vars"]`. Build `Trigger -> Fill -> Peek -> Show -> Output`: **Fill** sets typed rows, **Peek** is a Code node that prints each variable's type, **Show** reads them back with references.

```python example=types app
for name, value in context["vars"].items():
    print(name, type(value).__name__, value)
```

```text example=types-run
Trigger.out -> Fill.in
Fill.pass -> Peek.in
Peek.pass -> Show.in
Show.pass -> Output.pass
```

```text setting=types-run.Fill.fields
count: number = 5
ok: boolean = TRUE
cfg: json = {"k": [1, 2]}
zip: string = 007
plain = 12
```

```text setting=types-run.Show.fields
c = ${var.count}
o = ${var.ok}
g = ${var.cfg}
p = ${var.plain}
```

The script sees the types:

```text expected=types-run step=Peek
count int 5
ok bool True
cfg dict {'k': [1, 2]}
zip str 007
plain str 12
```

The references give only text:

```text expected=types-run step=Show
{"c":"5","o":"true","g":"{\"k\":[1,2]}","p":"12"}
```

Note that **Show** stores the four texts as variables too, under the names `c`, `o`, `g` and `p`. A row without a type is text, which is why `plain` is text and `count` is a number.

## Typical mistakes

| Message | Cause and cure |
|---------|----------------|
| `Field 'a' (number): 'x' is not a number` | The row says `number` and the value is not. Fix the value, or drop the type. |
| `Field 'a' (boolean): 'yes' is not true or false` | A boolean row takes `true` or `false` in any case. |
| `Field 'a' (json): '{bad' is not valid JSON` | The value of a `json` row must be valid JSON. |
| `Invalid vars: the variables would exceed the limit of 32 KiB` | Too much in variables set otherwise than by an Edit Fields node. An Edit Fields node keeps a long value in a file and the variable stays the whole value ([Edit Fields in three modes](edit-fields.md)). |
| `variable 'a' is not set` | Nothing set `a` before this node, or the node that did failed. |

[Errors and cures](expressions-errors.md) lists the other messages.
