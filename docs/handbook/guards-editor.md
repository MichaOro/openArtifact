---
id: guards-editor
title: The guard editor
summary: The Guards page, every part of the guard editor (trigger, then, condition, escalation, logic), saving, publishing, versions, the preview and the limits of a definition.
order: 1620
since: 0.1.0
tags: [guard editor, library, trigger, escalation, publish, versions, preview, firing]
---

# The guard editor

A guard is defined on the page **Guards** and edited in the **guard editor**. This page describes both. What a guard watches is on [What a guard is](guards-basics.md); what its condition can test is on [Conditions and facts](guards-conditions.md).

## The Guards page

**Pipeline > Guards** lists every guard of the library as cards or as rows (a switch remembers your choice). A card shows the name, a chip for what fires the guard ("Every 1 minute", "On entered"), a chip for the consequence ("Pause the run"), a chip for the state (**Draft**, **v3 published**, **Draft has changes**), the condition in words ("Time without progress is at least 15 minutes") and **Used in N places**. Above the list: **Search by name or what it does** looks in the name, the description, the tags and the line a card shows of the guard, what fires it and its condition in words, as the page shows them in your language ("Every 1 minute", "Time without progress is at least 15 minutes"); **Filter** offers the **Tags** of the Guards page (two ticked tags show only the guards that carry both) and the **Status**, **All**, **Published** (the published version equals the draft) or **Unpublished** (never published, or the draft has changes); **Reset** takes the search and the filters away. The order is **Name A–Z** unless you choose another: **Name Z–A**, **Created, newest first**, **Created, oldest first**, **Changed, newest first**, **Changed, oldest first** or **Most used**. The search, the filters and the order are part of the address, so a reload, **Back** and a link keep them. The page remembers the order you chose last and starts with it when the address names none; **Reset** keeps the order. The first tag of a guard stands on its card, the others behind **+N**; a click on a tag shows only the guards with that tag, a second click all again. **Manage tags**, beside **New guard**, opens the window **Guard tags** to add, rename and delete the tags of the page. The empty page says: "No guards yet. A guard watches a pipeline, a stage or an action while it runs; make one with New guard and attach it in the pipeline editor."

- **New guard** opens an empty definition. Nothing is stored until you save. There are no ready-made guards: a guard is what you define.
- One click selects a guard and shows its panel. A double click, the pencil or **Enter** opens the editor.
- The panel has five tabs: **Overview** (trigger, condition as a sentence, consequence, the guard's own action, the escalation, the description, and all the guard's tags; a click on one filters the list by it), **Usage** (where it is attached; a switched-off attachment says **Off**, one whose guard was never published says **Not published**), **Versions**, **Changes** (who changed what) and **Preview**.
- The bin deletes a guard. It is refused while the guard is attached anywhere: the bin says "Detach it first: it is used in 2 places", and the call answers `The guard 'Round limit' is attached in 1 place: detach it first`. The own action of the guard stays, as an action definition like any other.

A definition has no switch of its own. Only an attachment is switched on or off.

## The editor window

The title is **Guard – NAME**. Click the name to rename it in place: **Enter** keeps it, **Escape** leaves the field. A guard needs a name ("Give the guard a name."), at most 120 characters. Under the title the window says in how many places the guard is used and "Only the published version applies.", and for a guard nobody published, "Not published yet: it watches nothing until it is published." The chip beside it (**Draft** or **v3 published**) opens a small window with **Publish** and **Discard draft**.

At the end of that line are the guard's tags: **Choose tags** lists the tags of the Guards page to tick (**Manage tags…** at its end adds one, also when the window is opened from the pipeline or action editor), and the cross of a chosen tag takes it off. The tags belong to the guard, not to its draft: **Save draft** saves them with it and they apply at once, and publishing neither needs nor copies them.

The buttons are **Delete** (only for a guard that exists; it asks "Delete the guard NAME? Its action stays."), **Cancel** and **Save draft**. A form with a field marked wrong answers "Fix the marked fields."

### Trigger

| Setting | What it says |
|---------|--------------|
| **Trigger** | **On an event** or **Every few seconds**. |
| **Events** (event trigger) | One or more of: **Entered (each round)**, **An action passed**, **An action erred**, **Left**, **The run fails**. At least one ("Choose at least one event."). The run waits for the guard at these moments and goes on as it decides. |
| **Check every (seconds)** (interval trigger) | How often the guard looks. Default 60. The operator's minimum applies (30 seconds unless the operator changed it): a shorter value is refused. |
| **Held for (seconds)** (interval, under **More options**) | The condition must have held at every check for this long before the guard fires. Default 0. |
| **Quiet after firing (seconds)** (interval, under **More options**) | After a firing the guard does not fire again for this long. Default 0. |

The three times can be at most 7 days (604,800 seconds).

### Then

| Setting | What it says |
|---------|--------------|
| **Consequence** | **Pause the run**, **Abort the run**, **Continue (only record it)**, **Run the guard's action**, **Notify**, **Ask the user**. See [Consequences](guards-consequences.md). Default **Pause the run**. |
| **If its action fails** | Only with **Run the guard's action**: **Pause the run** (default), **Abort the run** or **Continue (only record it)**. |
| **Firing** | **Every time** (default): whenever the condition holds and the escalation allows it. **First time only**: once in a run. A run that goes on after an answer is a new run. |

### Condition

The rule builder. **Add condition** adds a test: a field, an operator and a value. **Add group** adds a group that says **All of these (AND)** or **Any of these (OR)**. A group can hold groups, four levels deep at most, and a rule holds at most 50 conditions. An **empty condition never fires**. The facts are on [Conditions and facts](guards-conditions.md). Under the builder the editor says, in words, for how many of the places that run right now the condition holds.

### Escalation steps

Without steps the guard fires whenever its condition holds. A step slows it down: "From firing k on, every N rounds (or every N seconds)", counted from the last firing of the guard. The editor offers the rows **From firing**, **How many** and **Rounds or seconds**; **Add step** adds a row, **Remove this step** takes it away. Steps go up by their first firing, each number once, and a guard has at most 10.

Example: step 1 "from firing 1, every 5 rounds" and step 2 "from firing 2, every 3 rounds" makes a guard on a looping stage fire in round 5 (its first firing), then not before round 8, then every 3 rounds.

### Logic

The guard's own action, for the consequence **Run the guard's action**. Choose an action definition of the type **For guards**, or **New** (an empty guard action named "NAME (guard)"). **Edit** saves the guard first and then opens the action in the action editor; "Back to the guard" returns. With another consequence the section says "With the consequence chosen above, the guard runs no action of its own." and offers **Run an action when it fires**. See [Guard actions](actions-guard-actions.md).

### What a guard can watch (not shown)

A definition also stores which scopes it may be attached to. The editor does not show it, and a new definition may watch all five. A guard cannot be attached to a scope outside this list, and the list cannot be narrowed while the guard sits somewhere that it would no longer cover.

## Draft and published versions

A guard has a **draft** (what the editor changes) and numbered **published versions**, like a pipeline.

| You do | What happens |
|--------|--------------|
| **Save draft** | Only the draft changes. No run notices. |
| **Publish** | The draft becomes the next version. Runs that start from now on use it. A run that is already going keeps its version. It is refused when nothing changed. |
| **Discard draft** | The draft becomes the published version again. |
| **Publish again** (tab **Versions**) | Makes a new version with the content of an earlier one. The history stays and the draft is not touched. |
| Switch an attachment on or off | Acts **at once**, also on a run that goes on. It is not part of a version, so a guard can be switched off in an emergency. |
| Attach or detach | Not part of a version either. |

The tab **Versions** lists the versions, newest first; **In use** marks the published one. **Show** draws that version read-only in the Overview, with a way back to the draft. A run names the version in its history ("Round limit v3 fired at ..."); a run that started before versions existed names none.

A guard that was never published is a draft and watches nothing, even when it is attached. That is the most common reason for "my guard does nothing". The Usage tab says **Not published**.

## Preview

The tab **Preview** and the line under the condition count the places that run **right now** and for how many of them the condition holds: "Its condition holds for 1 of 2 running scopes right now." The count ignores the trigger, the escalation and the cap. With no condition it says "Add a condition to see where it would fire."; for a guard that is attached nowhere, "It watches nothing until it is attached to a pipeline, a stage or an action."; when nothing it watches runs, "Nothing it watches runs right now."

## The inputs of the guard's action, where it is attached

A guard with the consequence **Run the guard's action** whose action declares inputs on its Trigger ([Guard actions](actions-guard-actions.md)) gets its values from the place where it is attached. Each place keeps its own values. A guard without an action, or whose action declares no inputs, shows none of what follows.

- **When you attach it.** In the pipeline or action editor, **Attach guard** opens the attach dialog. Once you choose such a guard, the rows **Inputs of "ACTION"** appear below the field: one row per input, with its name, *(required)* and its default. **Attach** sends what you filled. A required input may stay empty, so you can set the place up before the value exists. The dialog then says what happens: "A required input without a value fails the guard's action when it fires; then "If its action fails" decides (now: Pause the run)."
- **Later, from the shield.** In the popup of the shield, the row of the guard has **Inputs** left of the **x** (Detach). It is there only when the guard needs inputs. A small warning mark sits on it while a required input without a default has no value here. It opens the window **Guard inputs – NAME**, which says which action runs and where the guard fires ("Runs "Judge" when it fires at the stage "Gap Analysis"."). Each change is saved when you leave the field. A value the server refuses is said under the rows, with its sentence.
- **In the node window.** The **Guards** section of a node lists its guards. A guard whose required input has no value here carries the same mark; its tooltip names the inputs.

A row takes text, a reference or both, like the inputs of an action node: `${card.title}`, `${var.NAME}`, `${now}` or the output of a node of the pipeline or action you are in (`${node:(Summarise).output}`; the name is shown, the id is stored). The suggestions and the **Mapping explorer** work in these rows as in a node window: the tree button beside the close button opens the explorer, and a click on a value puts it in the row that has the focus.

`${input.NAME}` and `${loop.NAME}` are values of the action that runs. Only a guard on a **node** of an action may read them: there the explorer and the suggestions offer them. On a pipeline, a stage, an action card or a whole action they are not offered, the explorer copies them instead of putting them in ("a guard here cannot read the inputs or the loop of an action"), and the server refuses them: `The input 'history' cannot read ${input.topic} on a stage: only a guard on a node of an action knows the inputs and the loop of the action that runs`.

The values are read when the guard fires; what happens when one cannot be read is on [Consequences](guards-consequences.md). Like attaching, filling the values acts at once and is no version: a run that goes on keeps the values it started with.

### What the checks say about these values

The values of a place are not part of any version, so the checks say what they will do at the next start:

- **The check of the pipeline or action that holds the place** (before you publish it, and before a dry run of its draft) looks at each place that is switched on and whose guard is published. Warnings: a required input without a value and without a default (`guard_input_not_given`), a value for an input the action does not declare (`guard_input_unknown`), and values while the guard runs no action that takes inputs (`guard_inputs_unused`). The references in the values are checked like those of a node setting: a node that is not there is an error. On a node they are read like a setting of that node, so a node that is not in front of it is a warning. On a pipeline, a stage, an action card or a whole action no order is judged. Each message names the guard and the input: `guard 'Logic health', input 'history': ${node:Nobody.output}: no node of this graph is called 'Nobody' (...)`. Publishing asks you to confirm, as for anything else the check says. A dry run of the draft does not start on an error and names the guard.
- **Publishing the guard's action** with other inputs warns about each place of the guards that run it, in the words of a stage that runs the action: `Guard 'Logic health' at node 'Summarise' of action 'Analyze' gives a value to 'history', which the new version no longer declares`, or `... has no value for the new required input 'rounds'`.
- **Publishing the guard** when it now runs another action, or none: the version is published, and the window then lists the places whose values no longer fit, in the same words ("Published: check where the guard is attached"). It never refuses the publication. Publish again (a rollback) says it too.

## Limits of a definition

| Limit | Value |
|-------|-------|
| Name | 1 to 120 characters |
| Description | at most 500 characters |
| Guards in the library | 1,000 |
| Guards attached to one pipeline or action definition | 100 |
| Escalation steps | 10 |
| Conditions in a rule | 50, in groups four levels deep |
| Interval times | at most 7 days |

Related: [Guard messages and limits](guards-mistakes.md), [Consequences](guards-consequences.md).
