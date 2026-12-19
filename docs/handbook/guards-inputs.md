---
id: guards-inputs
title: The inputs of a guard's action
summary: How a guard hands its own action values from the run it watches. The inputs are declared on the action's Trigger and filled where the guard is attached (attach dialog, window Guard inputs, Mapping tab). The page covers what the action gets when the guard fires, what a missing value does, what the checks and the Guards page say, and a worked example of a guard on an If node.
order: 1625
since: 0.7.0
tags: [guard, guard action, inputs, attach, mapping, check, publish, example]
---

# The inputs of a guard's action

A guard whose consequence is **Run the guard's action** can hand that action values from the run it watches: the output of a node, a field of the card, a variable, a fixed text. The guard has no inputs of its own. They are the inputs its action declares, and **each place where the guard is attached** fills them. A guard without an action (rounds, time, repeats, then pause, ask or notify) needs no inputs and shows none of what follows.

The way is always the same: declare the inputs on the action, attach the guard and map the values, and the action reads them when the guard fires.

## Declare the inputs on the guard's action

Open the guard's action in the action editor (in the guard window, section **Logic**, **Edit**). Open its **Trigger**, tab **Inputs**, and add one row per value: name, type, **Required**, default, as for any action ([Inputs and outputs of an action](actions-inputs-outputs.md)). Publish the action: the places fill the inputs of the version that runs. Inside the action you read them as `${input.NAME}`, beside the guard values `${var.guard_NAME}` ([Guard values in an action for guards](graph-editor-mapping.md#guard-values-in-an-action-for-guards)). The Trigger window of a guard action says that its inputs are filled where the guard is attached.

## Where the values are filled

Each place keeps its own values: the same guard on two stages can give its action two different values.

- **When you attach it.** In the pipeline or action editor, **Attach guard** opens the attach dialog. Once you choose such a guard, the rows **Inputs of "ACTION"** appear below the field: one row per input, with its name, *(required)* and its default. **Attach** sends what you filled. A required input may stay empty, so you can set the place up before the value exists. The dialog then says what happens: "A required input without a value fails the guard's action when it fires; then "If its action fails" decides (now: Pause the run)." *now* is what the published version of the guard does, since a run uses that version; a draft that changed **If its action fails** counts once it is published. For a guard nobody published the sentence ends with "(now: not published, it watches nothing yet)".
- **Later, from the shield.** In the popup of the shield, the row of the guard has **Inputs** left of the **x** (Detach). It is there only when the guard needs inputs. A small warning mark sits on it while a required input without a default has no value here. It opens the window **Guard inputs – NAME**, which says which action runs and where the guard fires ("Runs "Judge" when it fires at the stage "Gap Analysis"."). Each change is saved when you leave the field. A value the server refuses is said under the rows, with its sentence.
- **In the node window.** The **Guards** section of a node lists its guards. A guard whose required input has no value here carries the same mark; its tooltip names the inputs.

A row takes text, a reference or both, like the inputs of an action node: `${card.title}`, `${var.NAME}`, `${now}` or the output of a node of the pipeline or action you are in (`${node:(Summarise).output}`; the name is shown, the id is stored). The suggestions and the **Mapping explorer** work in these rows as in a node window: the tree button beside the close button (in the attach dialog too) opens the explorer, and a click on a value puts it in the row that has the focus.

`${input.NAME}` and `${loop.NAME}` are values of the action that runs. Only a guard on a **node** of an action may read them: there the explorer and the suggestions offer them. On a pipeline, a stage, an action card or a whole action they are not offered, the explorer copies them instead of putting them in ("a guard here cannot read the inputs or the loop of an action"), and the server refuses them: `The input 'history' cannot read ${input.topic} on a stage: only a guard on a node of an action knows the inputs and the loop of the action that runs`.

Like attaching, filling the values acts at once and is no version: a run that goes on keeps the values it started with. Scripts fill them with `PUT /api/guard-attachments/ID/inputs` (see the [guide of guards](../guides/guards.md)).

## In the Mapping tab

A value of a place that reads the output of a node is a line of the **Mapping** tab, drawn like the line of a node's own setting: from the node it reads to the card the guard watches (the node of an action, the stage frame or the action card of a pipeline). A value that reads an input, `${input.NAME}`, is a line in the same way, from the **Trigger**, which declares the inputs; when the Trigger does not declare that name it is the red dash-and-dot line of a value that is not there, and its details say why (for `${input.max_rounds}`: "Trigger declares no inputs, so it has no value max_rounds to read."). A guard on a whole pipeline or action has no card, so its values are only in its window. Click the line: the details list the reference with a shield and the place, "in Check again, guard "Health", input history". **Edit** opens the window **Guard inputs – NAME** on that input; a change there moves the line at once. **Remove** takes the reference out of the place, and **Undo** puts it back, as for a setting. A new value is mapped the same way: drag from the anchor of a node onto the watched card (onto the empty part of a stage frame for a guard on a stage), and the picker lists each input of the guard's action as a place, "input history" under "Guard "Health"" with the shield; a value goes into an input that has text at its end. **Undo** takes it back. The Trigger has an anchor too once it declares inputs, and the picker offers them as its values: `${input.NAME}` goes into an input of a guard on a node like any other value; on a stage frame or an action card of a pipeline the picker does not take it and says why ("A guard here cannot read the inputs or the loop of an action. Choose a value of a node."). A reference to a node that is not there any more is counted in the red badge of the watched card. The tab shows the value, never how the run keeps it. Fixed values, `${card.*}`, `${var.*}` and a required input without a value make no line; a guard that needs no inputs adds nothing.

## When the guard fires

The values are read at the moment the guard fires, on a copy of the run, with the rules of the inputs of an action card: the default for an input without a value, the input's type, a long value whole. The action reads `${input.NAME}` and nothing of the inputs of the action it watches. An input that **cannot be given** (required and empty, of the wrong type, a reference that cannot be read) fails the action before it runs: **If its action fails** decides, and the History names the input. So a missing value never silences a guard that should stop a run; choose **Continue (only record it)** there if the run should go on. The rules, the messages and what the History and the flow page show of the values are on [Consequences](guards-consequences.md#run-the-guards-action).

## What the checks say about these values

The values of a place are not part of any version, so the checks say what they will do at the next start:

- **The check of the pipeline or action that holds the place** (before you publish it, and before a dry run of its draft) looks at each place that is switched on and whose guard is published. Warnings: a required input without a value and without a default (`guard_input_not_given`), a value for an input the action does not declare (`guard_input_unknown`), and values while the guard runs no action that takes inputs (`guard_inputs_unused`). The references in the values are checked like those of a node setting: a node that is not there is an error. On a node they are read like a setting of that node, so a node that is not in front of it is a warning. On a pipeline, a stage, an action card or a whole action no order is judged. Each message names the guard and the input: `guard 'Logic health', input 'history': ${node:Nobody.output}: no node of this graph is called 'Nobody' (...)`. Publishing asks you to confirm, as for anything else the check says. A dry run of the draft does not start on an error and names the guard.
- **Publishing the guard's action** with other inputs warns about each place of the guards that run it, in the words of a stage that runs the action: `Guard 'Logic health' at node 'Summarise' of action 'Analyze' gives a value to 'history', which the new version no longer declares`, or `... has no value for the new required input 'rounds'`.
- **Publishing the guard** when it now runs another action, or none: the version is published, and the window then lists the places whose values no longer fit, in the same words ("Published: check where the guard is attached"). It never refuses the publication. Publish again (a rollback) says it too. **Publish** and **Publish again** in the tab **Versions** of the Guards page show the same list once you confirmed.

The messages when a value is refused are on [Guard messages and limits](guards-mistakes.md#messages-when-you-fill-the-inputs-of-a-guards-action).

## On the Guards page

- **The guard window**, section **Logic**: below the chosen action, **Inputs of the action** lists what that action takes, one line per input with its name, its type and *(required)* or its default, read from the version of the action that runs ("Inputs of the action (v4 runs)"). Below the list: each place where this guard is attached gives these values. You fill them at the places, not here. An action that declares no inputs shows nothing. When the published version of the guard runs another action, or none, a note says that the places fill these inputs only once this draft is published.
- **The tab Usage** of the panel lists the places with the link to each, as before, and under each place the state of its values, in the words of the editors: "Every required input of its action has a value.", "A required input of its action has no value here: history", or "Values its action does not take (they are not used): history" (a value for an input the action does not declare, or values while the guard runs no action that takes inputs). The last two carry the warning mark of the shield's row. The values themselves are in the window **Guard inputs** of the place and in the Mapping tab. A guard that needs no inputs shows no such line.

## Example: a guard on an If node that judges the fifth round

The action **Analyze** works in a loop. A Code node **Count** does one round and writes the line of that round to its data (`log`, for example `round 5: stuck`). An If node **Decide** sends the run back to **Count** (**Not pass**) until the work is done (**Pass**). Nothing in it stops a loop that never gets done. A guard on **Decide** looks from the fifth round on, and its own action decides whether the run goes on:

1. **The guard's action.** On the page **Actions**, tab **Guard actions**, **New guard action** "Judge". On its **Trigger**, tab **Inputs**, add `history` (Text, **Required**). Switch on **On Fail** of the Output. Add an If node with the condition `${input.history}` contains `healthy`, and connect the Trigger to it, **Pass** to **On Pass** of the Output and **Not pass** to **On Fail**. Publish it.
2. **The guard.** On the page **Guards**, **New guard** "Health": **Trigger** **On an event**, **Entered (each round)**; **Condition** *Rounds of the scope is at least 5*; **Consequence** **Run the guard's action**, **If its action fails** **Pause the run**; **Logic** "Judge". The section lists `history`, Text, *(required)*. Save and publish.
3. **Attach and map.** In the action editor of **Analyze**, the menu of **Decide**, **Add guard**, **Attach guard**, "Health". The row `history` appears: write `${node:(Count).data.log}`, or put it in with the explorer. **Attach**. The Mapping tab now has a line from **Count** to **Decide**.
4. **The run.** The guard fires at the fifth entry of **Decide** and at each one after it. Its action gets the line of that round. When the line says `healthy`, "Judge" ends at **On Pass** and the run goes on; the guard judges again in round 6. Otherwise "Judge" ends at **On Fail** and the run is paused: `Paused by guard Health fired at node 'Decide' of action 'Analyze': round 5`. The History names what the action was given: `Its action was given: history (14 characters)`.

**The record of the last rounds.** A reference to a node reads only its newest result. When the action should judge the rounds before too, two ways give it that record:

- **Built by the watched action and mapped.** The Code node adds the line of each round to its own earlier data (it reads them from `context.json`) and returns the whole list; the place maps it, as in step 3. A long record arrives whole. (An Edit Fields variable works too, but all the variables of a run share 32 KiB.)
- **Read by the guard's action.** A SQLite node of the guard's action reads `v_guard_steps` (one row for each visit of a node, with its outcome and reason) for `${var.guard_execution}`, with no mapping at all.

Related: [The guard editor](guards-editor.md), [Consequences](guards-consequences.md), [Guard actions](actions-guard-actions.md).
