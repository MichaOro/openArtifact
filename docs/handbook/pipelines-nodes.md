---
id: pipelines-nodes
title: The nodes of a pipeline
summary: The five nodes a pipeline is made of - Trigger, Stage, Action, Pipeline and Complete - with their ports, their settings and what each does when the pipeline runs.
order: 530
since: 0.1.0
tags: [trigger, stage, action, pipeline node, complete, ports, settings, inputs, outputs, called pipeline]
---

# The nodes of a pipeline

A pipeline has five kinds of node of its own; an **If**, a **Switch** or a **Timer** may also stand between the actions of a stage and on the line between the stages (see below). This page says what each one is, which ports it has (the connection points: a name on the page, a label in the editor) and which settings its window has. The execution nodes that do work (Edit Fields, Code, HTTP and the others) are not nodes of a pipeline, with the exceptions of If and Switch, which only choose a way, and Timer, which only waits: they live inside an **action definition**, which an **Action** of the pipeline runs. How to place, move and connect nodes is in the chapter about the graph editor; how the run walks through them is in [The way through a pipeline](pipelines-order.md).

| Node | Label of the port as the editor shows it | Port as written on the pages |
|------|------------------------------------------|------------------------------|
| Trigger | **Next** | `Trigger.out` |
| Stage | **Start** (in), **End** (in), **First action** (out), **Next** (out) | `Stage.start`, `Stage.end` (each as source and as target) |
| Action | **Input**, **On Pass**, **On Error** | `Action.in`, `Action.pass`, `Action.error` |
| Pipeline | **Input**, **Next** | `Pipeline.in`, `Pipeline.out` |
| Complete | **Input** | `Complete.in` |

Double-click a node (or select it and press Enter) to open its window. The window of the Trigger has two registers, **Inputs** and **Dry run** (the second is described in [Dry run and observe mode](pipelines-dry-run.md)); the window of every other node shows its settings.

## Trigger

The beginning of the pipeline. It is made with the pipeline and cannot be deleted: the editor says "The trigger, the output and the end cannot be deleted.", and the server answers `The trigger of a pipeline stays`.

- Port: **Next**, one connection to the first stage (or the first Pipeline node).
- Setting **Inputs**: the values the pipeline takes from whoever runs it. Each input has a name, a type (**Text**, **Number**, **True or false**, **Choice**, **List of texts**), whether it is required and a default. A name starts with a letter or `_` and holds letters of either case, digits and `_` (at most 32 characters); a Trigger has at most 30 inputs. A node inside reads an input as `${input.NAME}`.

A start by hand gives the pipeline no input values: the card is the input. Values for inputs come from a Pipeline node that calls this pipeline, and from the form of a dry run. A required input that has no value fails where it is read. Inputs are explained with the other references in [Variables and references](variables-and-references.md).

## Stage

A step of the pipeline and a frame for its actions. Add one with the `+` menu of the canvas (cluster **Structure**, entry **Stage**).

- Ports: **Start** (in) takes the connection of the Trigger, of the stage before or of an output of an If or a Switch; **First action** (out) leads to the action the stage begins with; **End** (in) takes the connection of the last action; **Next** (out) leads to the next stage or to the Complete.
- Settings: only its name. A stage is renamed on the canvas (F2); the name is what the card window, the history and the trace show.
- The `+` in the header of the stage (**Add to stage**) offers **Action**, **Guard**, **If** and **Switch**; **Action** makes a new empty action inside it. The window of a stage also has the buttons **New** (the same) and **Delete**.
- A stage is a frame: an action belongs to the stage it was made in or dropped into. Deleting a stage deletes its actions.
- A guard can be attached to a stage (the shield on the canvas, or **Add guard** in its window). Guards have their own chapter.

A stage that the line from the Trigger does not reach is not part of the pipeline: it stays in the draft and never runs.

## Action

One step inside a stage. It does not do work by itself: it runs an **action definition**, a small graph of execution nodes that has its own editor (see [Getting started](getting-started.md) for the first one; the chapter about actions explains the definition in depth).

- Ports: **Input**, **On Pass** and, only while **If the action fails** is set to **Error output**, **On Error**.
- The window shows the register **Settings** with:
  - **Definition**: the action definition to run (the empty choice reads **Not defined**). **New** makes a definition and links it, **Edit** opens it and brings you back with the link **Back to ...**, **Delete** removes the action from the stage.
  - **If the action fails**: **Stop the run** (the run ends as failed; the default), **Continue** (go on through On Pass and keep the error as data) or **Error output** (go on through On Error).
  - **Retry on fail**: run the action again when it fails, all its nodes; the run does not start over. **Max. tries** counts the first try; **Wait between tries** is the pause. Writes in it (HTTP, Postgres, GitHub) can happen twice.
  - **Inputs**: a value for each input the definition declares on its Trigger: text, a card field such as `${card.name}` or the output of an earlier node. An empty value uses the default; a required input without one fails the run. The rows are the inputs of the version of the definition that runs, so a new input is a row once the definition is published. In the **Mapping** tab each row is a place for a value, and a reference in a row is a line (see [The Mapping tab](graph-editor-mapping.md#in-a-pipeline)).
- An action is named by its definition, so it cannot be renamed on the canvas. An action that is linked to no definition shows **Empty action**, passes at once and leaves no step.

Choosing **Error output** also switches on the On Fail output of the definition's own Output node; the editor tells you with "Also switched on in the action 'NAME'; it applies to N other use." because the definition is shared by every action that runs it.

## If, Switch and Timer in a stage and between the stages

An **If** or a **Switch** may stand between the actions of a stage, and on the line between the stages. It chooses the way the run takes inside the stage, or the next stage, by the same conditions and rules as in an action definition ([If](node-if.md), [Switch](node-switch.md)); it runs no definition and does no other work.

- Add one inside a stage with the `+` in the header of the stage, or let go of a line inside the stage and pick it from the menu. Add one on the line with the `+` menu of the editor, or let go of a line outside every stage; a stage's own `+` is not needed. A node cannot be moved from the line into a stage or back: it is made where it belongs.
- Ports: **Input** and its outputs (**Pass** and **Not pass** for an If, one output per rule and **Else** for a Switch). The outputs lead to actions of the same stage, to another If or Switch of it, or to the **End** of the stage. An action's **On Pass** may lead to an If or a Switch in the same way.
- A stage is a frame for these nodes too: a line from them reaches only nodes of their own stage and its End, and nothing outside leads into them. The stage **First action** must still be an action. An If or a Switch on the line leads, by its outputs, to the **Start** of a stage, to a Pipeline node, to another If or Switch of the line or to the Complete; the Trigger, the **Next** of a stage and the **Next** of a Pipeline node may lead to it. Two outputs may lead to the same node, and an output may lead back to a node the line already passed (a loop): see [The way through a pipeline](pipelines-order.md).
- A Switch whose fallback is **None** ends the stage as passed when no rule holds: the run goes on with what follows the stage.
- A **Timer** ([Timer](node-timer.md)) is placed the same way, with the same frame rules, and has one input and one output, **Next**. It waits its **Seconds** and goes on. Unlike the outputs of an If or a Switch, **Next** may stay unconnected: the stage, or the run on the line, ends there as passed.
- An output that the run leaves by must be connected. Otherwise the run ends as failed with `"NAME": the port "Pass" has no connection` (the name of the node, then the port as the editor labels it). The check before a publication warns about such an output and about a node no line from the first action reaches.
- In the **Mapping** tab the conditions of an If and the rules of a Switch are places for a value, and the result of the node (`output`, `data`) can be read like that of an action. A Timer takes no reference; the values it leaves are empty.
- Conditions may read what an earlier action made, as `${node:ID.output}` or `${var.NAME}`; see [Variables and references](variables-and-references.md). A guard cannot be attached to them.

## Pipeline

A node of the main line, between the Trigger, the stages and the Complete, that runs another pipeline in its place, so that a piece of work is built once and used by many pipelines.

- Ports: **Input** and **Next**.
- Setting **Calls**: the pipeline to run (the empty choice reads **Not chosen**); **New** makes one, **Edit** opens it. The node is named by the pipeline it calls.
- Setting **Inputs**: a value for each input the called pipeline declares on its Trigger, in the version of it that runs. The **Mapping** tab treats them like the inputs of an action.
- What it gives back: the called pipeline's **Complete** works out its outputs where the called pipeline ends, and they become the data of the Pipeline node.
- The called pipeline runs the version that is published when the outer run starts (its draft while nothing is published); both are frozen together with the outer pipeline.

A Pipeline node without a pipeline fails the run with `"NAME" has no pipeline chosen`. A pipeline cannot call itself, not even through others: the choice is refused with "A pipeline cannot call itself, not even through other pipelines". A chain of pipelines that call each other holds at most 5 pipelines, the outer one included; a longer chain is refused at the start with "Pipelines are nested too deeply".

## Complete

The end of the pipeline. Made with the pipeline, it cannot be deleted (`The complete of a pipeline stays`).

- Port: **Input**.
- Setting **Outputs**: what the pipeline hands back, each with a name, a type and a value (text or references such as `${input.who}`). It matters only when another pipeline calls this one through a Pipeline node. A run that is started on a card does not need a connection to the Complete to end: the run is done after its last stage. In the **Mapping** tab the value of each output is a place, and **+ New output field** adds an output.

## A complete example: a pipeline that calls a pipeline

The pipeline `Greeter` takes the input `who`, runs one action and hands back `greeting`. A second pipeline calls it for the title of the card. The action of `Greeter` runs this definition, whose Trigger declares the required input `who`:

```text example=hello
Trigger.out -> Hello.in
Hello.pass -> Output.pass
```

```text setting=hello.Hello.fields
message = Hello ${input.who}
```

The Complete of `Greeter` declares the output `greeting` with the value `Hello ${input.who}`, and the **Inputs** of its action map `who` to `${input.who}`. The calling pipeline has only the Pipeline node:

```text example=call
Trigger.out -> Greeter.in
Greeter.out -> Complete.in
```

```text setting=call.Greeter.input_values
who = ${card.title}
```

The steps of the called pipeline appear in the execution of the outer run, one level deeper. The step of the node `Hello` shows that the input arrived:

```text expected=call step=Hello
{"message":"Hello Release notes"}
```

The Pipeline node itself leaves the data `{"greeting": "Hello Release notes"}`, which the Context register of the execution shows and which a later node reads through the reference list of the editor.

## Related pages

- [The way through a pipeline](pipelines-order.md): the order in which stages and actions run.
- [The pipeline editor](pipelines-editor.md): the screen these nodes are drawn on.
- [Variables and references](variables-and-references.md): `${card.NAME}`, `${input.NAME}` and the result of a node.
