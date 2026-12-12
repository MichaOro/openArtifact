---
id: guards-inputs
title: The inputs of a guard's action
summary: The values the inputs of a guard's action get where the guard is attached, the attach dialog, the window Guard inputs, what a place may read, their lines in the Mapping tab, what the Guards page shows of them, and what the checks and publishing say about these values.
order: 1625
since: 0.7.0
tags: [guard, guard action, inputs, attach, mapping, check, publish]
---

# The inputs of a guard's action

## Where the values are filled

A guard with the consequence **Run the guard's action** whose action declares inputs on its Trigger ([Guard actions](actions-guard-actions.md)) gets its values from the place where it is attached. Each place keeps its own values. A guard without an action, or whose action declares no inputs, shows none of what follows.

- **When you attach it.** In the pipeline or action editor, **Attach guard** opens the attach dialog. Once you choose such a guard, the rows **Inputs of "ACTION"** appear below the field: one row per input, with its name, *(required)* and its default. **Attach** sends what you filled. A required input may stay empty, so you can set the place up before the value exists. The dialog then says what happens: "A required input without a value fails the guard's action when it fires; then "If its action fails" decides (now: Pause the run)." *now* is what the published version of the guard does, since a run uses that version; a draft that changed **If its action fails** counts once it is published. For a guard nobody published the sentence ends with "(now: not published, it watches nothing yet)".
- **Later, from the shield.** In the popup of the shield, the row of the guard has **Inputs** left of the **x** (Detach). It is there only when the guard needs inputs. A small warning mark sits on it while a required input without a default has no value here. It opens the window **Guard inputs – NAME**, which says which action runs and where the guard fires ("Runs "Judge" when it fires at the stage "Gap Analysis"."). Each change is saved when you leave the field. A value the server refuses is said under the rows, with its sentence.
- **In the node window.** The **Guards** section of a node lists its guards. A guard whose required input has no value here carries the same mark; its tooltip names the inputs.

A row takes text, a reference or both, like the inputs of an action node: `${card.title}`, `${var.NAME}`, `${now}` or the output of a node of the pipeline or action you are in (`${node:(Summarise).output}`; the name is shown, the id is stored). The suggestions and the **Mapping explorer** work in these rows as in a node window: the tree button beside the close button opens the explorer, and a click on a value puts it in the row that has the focus.

`${input.NAME}` and `${loop.NAME}` are values of the action that runs. Only a guard on a **node** of an action may read them: there the explorer and the suggestions offer them. On a pipeline, a stage, an action card or a whole action they are not offered, the explorer copies them instead of putting them in ("a guard here cannot read the inputs or the loop of an action"), and the server refuses them: `The input 'history' cannot read ${input.topic} on a stage: only a guard on a node of an action knows the inputs and the loop of the action that runs`.

The values are read when the guard fires; what happens when one cannot be read is on [Consequences](guards-consequences.md). Like attaching, filling the values acts at once and is no version: a run that goes on keeps the values it started with.

## In the Mapping tab

A value of a place that reads the output of a node is a line of the **Mapping** tab, drawn like the line of a node's own setting: from the node it reads to the card the guard watches (the node of an action, the stage frame or the action card of a pipeline). A guard on a whole pipeline or action has no card, so its values are only in its window. Click the line: the details list the reference with a shield and the place, "in Check again, guard "Health", input history". **Edit** opens the window **Guard inputs – NAME** on that input; a change there moves the line at once. **Remove** takes the reference out of the place, and **Undo** puts it back, as for a setting. A new value is mapped the same way: drag from the anchor of a node onto the watched card (onto the empty part of a stage frame for a guard on a stage), and the picker lists each input of the guard's action as a place, "input history" under "Guard "Health"" with the shield; a value goes into an input that has text at its end. **Undo** takes it back. A reference to a node that is not there any more is counted in the red badge of the watched card. The tab shows the value, never how the run keeps it. Fixed values, `${card.*}`, `${var.*}`, `${input.*}` and a required input without a value make no line; a guard that needs no inputs adds nothing.

## On the Guards page

- **The guard window**, section **Logic**: below the chosen action, **Inputs of the action** lists what that action takes, one line per input with its name, its type and *(required)* or its default, read from the version of the action that runs ("Inputs of the action (v4 runs)"). Below the list: each place where this guard is attached gives these values. You fill them at the places, not here. An action that declares no inputs shows nothing. When the published version of the guard runs another action, or none, a note says that the places fill these inputs only once this draft is published.
- **The tab Usage** of the panel lists the places with the link to each, as before, and under each place the state of its values, in the words of the editors: "Every required input of its action has a value.", "A required input of its action has no value here: history", or "Values its action does not take (they are not used): history" (a value for an input the action does not declare, or values while the guard runs no action that takes inputs). The last two carry the warning mark of the shield's row. A guard that needs no inputs shows no such line.

## What the checks say about these values

The values of a place are not part of any version, so the checks say what they will do at the next start:

- **The check of the pipeline or action that holds the place** (before you publish it, and before a dry run of its draft) looks at each place that is switched on and whose guard is published. Warnings: a required input without a value and without a default (`guard_input_not_given`), a value for an input the action does not declare (`guard_input_unknown`), and values while the guard runs no action that takes inputs (`guard_inputs_unused`). The references in the values are checked like those of a node setting: a node that is not there is an error. On a node they are read like a setting of that node, so a node that is not in front of it is a warning. On a pipeline, a stage, an action card or a whole action no order is judged. Each message names the guard and the input: `guard 'Logic health', input 'history': ${node:Nobody.output}: no node of this graph is called 'Nobody' (...)`. Publishing asks you to confirm, as for anything else the check says. A dry run of the draft does not start on an error and names the guard.
- **Publishing the guard's action** with other inputs warns about each place of the guards that run it, in the words of a stage that runs the action: `Guard 'Logic health' at node 'Summarise' of action 'Analyze' gives a value to 'history', which the new version no longer declares`, or `... has no value for the new required input 'rounds'`.
- **Publishing the guard** when it now runs another action, or none: the version is published, and the window then lists the places whose values no longer fit, in the same words ("Published: check where the guard is attached"). It never refuses the publication. Publish again (a rollback) says it too. **Publish** and **Publish again** in the tab **Versions** of the Guards page show the same list once you confirmed.

Related: [The guard editor](guards-editor.md), [Consequences](guards-consequences.md), [Guard actions](actions-guard-actions.md).
