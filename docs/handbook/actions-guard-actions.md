---
id: actions-guard-actions
title: Guard actions
summary: The second purpose of an action definition, For guards, what is different about a guard action (only guards run it, only it may hold a SQLite node, its steps are not part of the run), and how to change the purpose of a definition.
order: 760
since: 0.1.0
tags: [guard action, purpose, for guards, sqlite, type]
---

# Guard actions

Every action definition has a **Type**, also called its purpose:

- **For pipelines** (shown as **Pipeline**): a stage of a pipeline runs it. This is the ordinary case, and everything else in this chapter is about it.
- **For guards** (shown as **Guard**): only a **guard** runs it. A guard is a watcher that you attach to a pipeline, a stage or an action; one of the things it can do when its condition holds is to run its own action. Guards are explained in their own chapter (16); this page says only what makes the action of a guard special.

A guard action is built in the same editor, has the same Trigger and Output, the same failures and the same versions. The page [The list of actions](actions-list.md) keeps them on their own tab, **Guard actions**.

## What is special about a guard action

| Difference | What it means |
|------------|---------------|
| **Who runs it** | Only a guard. A stage refuses it: `'Judge' is a guard action: only a guard can run it, a stage takes a pipeline action`. |
| **SQLite node** | Only a guard action may hold the **SQLite** node and the **SQLite Tool**. They read the application's own data, for example to judge the health of runs. In a pipeline action they are refused: `A SQLite can only be used in a guard action`. |
| **Inputs** | The inputs its Trigger declares are filled by **each place where the guard is attached**, not by a stage: the place maps a value onto each input, and the action reads it as `${input.NAME}`. An input that cannot be given (required and without a value, of the wrong type) makes the action fail, so the guard's **If its action fails** decides. Besides its inputs it gets the guard values `${var.guard_*}`. See [Consequences](guards-consequences.md#run-the-guards-action). |
| **Outputs** | Nothing it hands back reaches the run it watches: what counts is whether it reaches its Output through **On Pass** (the run goes on) or not (the fallback). |
| **Steps** | The steps of a guard action are not recorded as steps of the run it watches, and a guard action is not watched by guards itself. Its steps are counted against a limit of their own, the same number as the run's (**Settings > Personal > Execution**). |

## Choose the purpose

You choose the type when you make the definition (the field **Type** of the window **New action**, or **New guard action** on the tab **Guard actions**) and you can change it later in **Properties**. The change is refused when it would break something. The messages name the cause:

| You try to ... | Message |
|----------------|---------|
| make a definition a guard action while a stage uses it | `'Greet' is used by the stages of 'Flow': take it out there before it becomes a guard action` |
| make it a pipeline action while a guard runs it | `'Plain' is run by the guard 'Health': choose another action there before it becomes a pipeline action` |
| make a definition that holds a SQLite node a pipeline action | `'Judge' holds 'SQLite', which can only be used in a guard action: take it out first` |

(Several names are written as `'A', 'B' and 'C'`, and with several guards the word is **guards**.) A published version counts too: a SQLite node that only the published version still holds blocks the change.

Related pages: [Actions and action definitions](actions.md), [The action editor](actions-editor.md).
