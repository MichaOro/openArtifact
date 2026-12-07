---
id: recipes-first-pipeline
title: "Recipe: a first pipeline with two stages"
summary: Build two actions and a pipeline of two stages from scratch, give the first action an input, hand its result to the second action and write it to the card as a comment and as a card field.
order: 2310
since: 0.1.0
tags: [recipe, first pipeline, stage, action, input, output, comment, card field]
---

# Recipe: a first pipeline with two stages

## Problem

You have a card with a title such as `Printer on floor 2 is broken`. You want every such card to get a short, uniform headline (`[normal] Printer on floor 2 is broken`), and you want that headline written on the card twice: as a comment that people read in the history of the card, and in a card field that you can read as `${card.headline}` in later pipelines. The work is two steps, so it is two stages: first make the headline, then write it down.

[Getting started](getting-started.md) builds one action with one node. This recipe goes further: an action with an input, a second action that takes the result of the first, and two kinds of write to the card.

## Wanted result

After one start on the card `Printer on floor 2 is broken`:

- the card has the comment `Summary: [normal] Printer on floor 2 is broken`;
- the card field `headline` holds `[normal] Printer on floor 2 is broken`;
- the run is `done` and the execution shows one step for each node.

## Prerequisites

- A card (see [Board and cards](board-and-cards.md)).
- A card field named `headline` of the type text. Open the menu of the board, choose **Artifact fields**, add a field with the name `headline` and the label `Headline`, and save. The name is the part you write in references.
- No runner, no network and no secret: every node of this recipe only reads and writes the run and the card.

## Nodes used

| Node | Where it is | What it does here |
|------|-------------|-------------------|
| Edit Fields ([Edit Fields in three modes](edit-fields.md)) | cluster Data | builds the headline from the inputs |
| Artifact | cluster Data | writes the comment and sets the card field |
| Stage and Action | cluster Structure, inside a pipeline | the two steps of the pipeline |

The Trigger, the Output and the Complete are in every definition or pipeline from the start.

## The pipeline

Two action definitions and one pipeline. The first definition is **Summarise**:

```text example=summarise
Trigger.out -> Build.in
Build.pass -> Output.pass
```

The second is **Report**:

```text example=report
Trigger.out -> Comment.in
Comment.pass -> Mark.in
Mark.pass -> Output.pass
```

The pipeline **Headline**, with the stages **Prepare** and **Publish**. In every stage the first action sits inside the stage; the port names are explained in [Getting started](getting-started.md):

```text example=headline
Trigger.out -> Prepare.start
Prepare.start -> Summarise.in
Summarise.pass -> Prepare.end
Prepare.end -> Publish.start
Publish.start -> Report.in
Report.pass -> Publish.end
Publish.end -> Complete.in
```

## Full configuration

Make the definitions first (**Pipeline > Actions > New action**), then the pipeline. Settings that are not named stay at their defaults.

### Definition Summarise

Open the **Trigger**, tab **Inputs**, and add two inputs. The topic is required; the priority has a default, so the pipeline does not have to give it:

```json setting=summarise.Trigger.inputs
[
  {"name": "topic", "type": "text", "required": true, "description": "What the card is about"},
  {"name": "priority", "type": "text", "default": "normal"}
]
```

The node **Build** is an Edit Fields node, mode **Mapping**. Field **Fields**:

```text setting=summarise.Build.fields
headline = [${input.priority}] ${input.topic}
```

Open the **Output**, field **Outputs**, and add one output. It hands the headline to the next action:

```json setting=summarise.Output.outputs
[
  {"name": "headline", "type": "text", "value": "${(Build).data.headline}"}
]
```

### Definition Report

The **Trigger** has one required input:

```json setting=report.Trigger.inputs
[
  {"name": "headline", "type": "text", "required": true}
]
```

**Comment** is an Artifact node. Resource **Comment**, operation **Add comment**, field **Comment**:

```text setting=report.Comment.operation
Add comment
```

```text setting=report.Comment.text
Summary: ${input.headline}
```

**Mark** is an Artifact node. Resource **Artifact**, operation **Update**, target **This artifact**. In the list **Changes** add one change, **Set field**, the field `headline`, the value below:

```text setting=report.Mark.resource
Artifact
```

```text setting=report.Mark.operation
Update artifact
```

```json setting=report.Mark.changes
[
  {"change": "field", "field": "headline", "value": "${input.headline}"}
]
```

### Pipeline Headline

Add two stages, rename them **Prepare** and **Publish**, put one action in each, and let the action of Prepare run **Summarise** and the action of Publish run **Report**. The inputs of an action are in its window under **Inputs**. The first action gives the topic the title of the card and leaves the priority empty, so the default applies:

```json setting=headline.Summarise.input_values
{"topic": "${card.title}"}
```

The second action takes what the first handed back:

```json setting=headline.Report.input_values
{"headline": "${node:Summarise.data.headline}"}
```

You do not need to publish anything for a first run; until something is published, the draft runs ([Draft, versions and publishing](pipelines-versions.md)).

## Example values

The card has the title `Printer on floor 2 is broken` and an empty body. Nothing else has to be filled in.

## Expected result

Start the pipeline on the card (**Start processing**). The step **Build** shows:

```text expected=summarise step=Build
{"headline":"[normal] Printer on floor 2 is broken"}
```

The action **Summarise** hands its output to the second action; the step **Comment** wrote this comment on the card:

```text expected=headline comments
Summary: [normal] Printer on floor 2 is broken
```

The step **Mark** passed, and the card field now holds the headline. Read it on the card or as `${card.headline}` in the next run.

## When it fails

The note of a failed run names the definition and the reason; the step of the node that failed shows the same reason. Open the execution of the card to see both ([Failures and their kinds](execution-nodes-failures.md)). Each message below was produced by the test of this page.

| What you see | Cause | What to do |
|--------------|-------|------------|
| `"Summarise" failed: Summarise: input 'topic' is required and has no value` | The row **topic** of the first action is empty. | Fill the row with `${card.title}`, or give the input a default. |
| `"Summarise" failed: Field 'headline': ${input.topc}: there is no input 'topc' here (the inputs are: topic, priority)` | A reference in **Build** is misspelled. The message lists the inputs that exist. | Correct the name in the field **Fields**. |
| `"Report" failed: Report: input 'headline' is required and has no value` | The row **headline** of the second action is empty or reads a result that is not there. | Fill the row with `${node:Summarise.data.headline}`: pick it from the list the editor offers after `${node:`. |
| `"Report" failed: Unknown field 'headline'. Fields: none` | The card field `headline` was not defined. The step **Mark** failed. | Define the field under **Artifact fields** and start again. |

The last row has a side effect that is worth knowing: the node **Comment** ran before **Mark** and has already written its comment. A failed run does not take back what an earlier node did. Start again and the card gets a second comment; delete the first one on the card if you do not want it.

If the run is `done` but the card has no comment, check that the action in the stage runs a definition (an action without one passes at once; see [Getting started](getting-started.md)).

## Another way

The node **Build** only joins two texts, so an Edit Fields node is the right tool. When the headline needs a calculation, use a Code node ([The Code node](code-node.md)) in its place. A script cannot read the inputs of the action (there is no `context["inputs"]`; a reference `${...}` is never filled in inside the script). It reads the variables of the run, so an Edit Fields node **Pick** in front of it turns the inputs into variables, and the script cuts a long title, which no reference can:

```text example=summarise-code
Trigger.out -> Pick.in
Pick.pass -> Build.in
Build.pass -> Output.pass
```

```text setting=summarise-code.Pick.fields
topic = ${input.topic}
priority = ${input.priority}
```

```python example=headline-code app
topic = context["vars"]["topic"]
priority = context["vars"]["priority"]
short = topic if len(topic) <= 30 else topic[:29].rstrip() + "..."
result = {"data": {"headline": f"[{priority.upper()}] {short}"}}
```

The Trigger has the same two inputs and the Output the same output as in **Summarise**:

```json setting=summarise-code.Trigger.inputs
[
  {"name": "topic", "type": "text", "required": true, "description": "What the card is about"},
  {"name": "priority", "type": "text", "default": "normal"}
]
```

```json setting=summarise-code.Output.outputs
[
  {"name": "headline", "type": "text", "value": "${(Build).data.headline}"}
]
```

For the card `Printer on floor 2 is broken and the toner is empty` the step **Build** hands over:

```json expected-data=summarise-code step=Build
{"headline": "[NORMAL] Printer on floor 2 is broken..."}
```

Use the Code node when the value needs a cut, a count, a date or a branch in Python; keep Edit Fields when the value is a text with references, because it needs no runner, shows its fields in the editor and cannot fail on a typo in code. A Code node runs only where the instance has a runner (see [The Code node](code-node.md)).

An even smaller pipeline puts both nodes into one definition and one stage: Build, Comment and Mark one after the other. Two stages are worth it when the steps are different in kind (prepare, then publish), when you want to start from the second stage alone (the card window lets you pick the stage), or when the same definition is used in other pipelines.

## Related pages

[Getting started](getting-started.md), [Inputs and outputs of an action](actions-inputs-outputs.md), [Comments and card fields](passing-data-card.md), [Worked examples and solution recipes](recipes.md).
