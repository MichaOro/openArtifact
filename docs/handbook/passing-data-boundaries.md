---
id: passing-data-boundaries
title: Actions, stages and loops
summary: What crosses the border of an action definition and what does not, how to hand data from one action to the next by outputs and inputs, and how data goes into and out of a loop.
order: 1540
since: 0.1.0
tags: [actions, stages, outputs, inputs, boundary, loops, variables]
---

# Actions, stages and loops

[Inputs and outputs of an action](actions-inputs-outputs.md) describes the contract of an action definition: the inputs on its Trigger, the outputs on its Output. This page says what the run does with data at the border, so that you can decide how much to rely on it.

## What crosses the border

| Data | Crosses to the next action and stage? |
|------|---------------------------------------|
| Variables (`${var.NAME}`) | Yes. There is one set for the execution. |
| Results of nodes (`${node:NAME.output}`, `.data`) | Yes. A node of another action is read by its name or its id. |
| The card (`${card.NAME}`) | Yes, as the card is when the node starts. |
| Comments, card fields, Workbench files | Yes. They are not part of the run context: they are on the card and in the store. |
| The inputs of an action (`${input.NAME}`) | **No.** Each action is given its own. |
| The item and the round of a loop (`${loop.*}`) | **No.** A loop ends where its action definition ends. |
| The outputs of an action | Only as the result of the action: `${node:NAME.data.OUTPUT}`, where NAME is the action as the stage shows it. |

Because variables and results cross, a second action **can** read what the first one left, with no contract. That works, but the second action then depends on names inside the first: rename or reorder a node of the first action and the second one fails. A contract does not have this problem, and the check before publishing can see it.

## An explicit hand-over

The definition **Greet** has one node, an Edit Fields node `Say`, and one output `greeting` (Text) with the value `${node:Say.data.g}`:

```text example=greet
Trigger.out -> Say.in
Say.pass -> Output.pass
```

```text setting=greet.Say.fields
g = Hi
```

The definition **Use** has the input `msg` (Text, required) and one Edit Fields node `Take`. The action of **Use** in stage 2 gives `msg` the value `${node:Greet.data.greeting}`; `Greet` is the name of the first action:

```text example=take
Trigger.out -> Take.in
Take.pass -> Output.pass
```

```text setting=take.Take.fields
by_input = ${input.msg}
by_variable = ${var.g}
```

```text expected=take step=Take
{"by_input":"Hi","by_variable":"Hi"}
```

`by_input` is the contract. `by_variable` works only because **Say** set a variable `g`: the run keeps it. Prefer the first.

If the second action asks for an input it was not given, it fails with `there is no input 'msg' here (the inputs are: none)`.

## Data into and out of a loop

- **In:** the list is the setting **List** of the For Each, read once before the first item. Inside the branch each node reads `${loop.item}`, `${loop.index}` and `${loop.count}`; `${loop.item.name}` reads a key of an item that is an object. Anything from before the loop (`${var.NAME}`, `${node:NAME.output}`) is readable too.
- **Out:** a node in the branch may set a variable, and it stays after the loop with the value of the last item ([Variables](expressions-variables.md)). A node of the branch that ran in the last round keeps its result, so `${node:Mark.output}` after the loop is the last item's. For every item, use **Collect per item**: a text made after each item and put together as the output of the For Each, which you read after **Done**. A comment, a Workbench file or a card field written in the branch is kept for every item.
- The loop nodes themselves are on [Lists and loops](lists-and-loops.md).

## Related pages

[The run context](expressions-context.md), [Explicit instead of implicit](explicit-instead-of-implicit.md) for the same rule with agents.
