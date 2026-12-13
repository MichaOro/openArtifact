---
id: getting-started
title: Getting started
summary: Sign in, make a first card, build a first pipeline with one action, start it on the card and find out what happened or why it failed.
order: 2
since: 0.1.0
tags: [onboarding, sign in, first run, first pipeline, tutorial]
---

# Getting started

This page takes you from a fresh instance to a first run: you sign in, make a card, build a pipeline that does one small thing, start it on the card and read the result. It needs about ten minutes and no code. The pipeline of the example is run by a test on a throwaway instance, and the output printed under it is the real one.

## The words you meet

| Word | What it is |
|------|-----------|
| Artifact, card | The unit of work. A card on the board with a title, a body, a lane and a number. |
| Pipeline | The path a card takes: a Trigger, one or more stages, a Complete. |
| Stage | A step of a pipeline. It holds actions. |
| Action | One step inside a stage. It runs an action definition. |
| Action definition | What an action does: a small graph of execution nodes between a Trigger and an Output. |
| Execution node | A node that does work: Edit Fields, a Code node, an HTTP node and others. |
| Run | Where a card is now in its pipeline and how it is going (running, done, failed, stopped). One per card. |
| Execution | The record of one start of a card: its steps and what each of them gave. Every start makes a new one. |

A **run** is where the card is now; an **execution** is what happened in one start and stays in the history.

## 1. Sign in

Open the address of your instance in a browser. A local installation answers on `http://localhost:2909`.

When the operator has set an access token, the sign-in page asks for it. Type it into **API token** and press **Sign in**. If the operator has set up single sign-on there is a second button on the page for it. A session lasts at most 30 days and ends after 7 days without use (the operator can change both). **Sign out** is in the header of every page. Ask the person who runs the instance for the token.

When the instance has no token there is no sign-in page: anyone who can reach the address is in. That is meant for a local try-out only. In that mode the nodes that run code refuse to run, which is why the example below does not use one.

The navigation has four entries: **Board**, **Pipeline** (with **Actions**, **Guards** and **Agents** below it), **Executions** and **Settings**. After a divider, **Assistant** opens the assistant panel (see [Working with the assistant](assistant-use.md)).

## 2. Make a first card

The **Board** shows three lanes: Backlog, In Progress and Done. A lane is a column of cards. Every lane has an **Add artifact** button. Press it in Backlog, give the card a title, for example `Write the release notes`, and a body if you like (the body is Markdown), and confirm the window **Create Artifact**.

The card gets a number. The number is permanent and is never given to another card, even after the card is deleted. Click the card to open it: the window has the tabs Details, Comments and History. More about cards: [Board and cards](board-and-cards.md).

## 3. Make a first action

The card does nothing yet. A pipeline says what happens to it, and an action inside the pipeline does the work, so you build from the inside out.

1. Open **Pipeline**; below it is **Actions**. Press **New action**. Give it the name `Hello`. A new action definition is born with a **Trigger** and an **Output**, already connected.
2. Open it. Press the `+` at the lower left of the canvas and choose **Edit Fields** (cluster Data). Select the node and press F2 to rename it to `Greeting`.
3. Double-click the node. The window has the mode **Mapping** by default and a field **Fields** with one `name = value` per line. Write:

```text setting=hello.Greeting.fields
message = Hello from ${card.title}
```

4. Connect the Trigger to the node and the node to the Output. Press on a port and drag to the port it should feed. Drawing a connection from the Trigger's **Next** port replaces the one that was there:

```text example=hello
Trigger.out -> Greeting.in
Greeting.pass -> Output.pass
```

The line `Trigger.out -> Greeting.in` means: draw a connection from the output port `out` of the node `Trigger` (the editor labels it **Next**) to the input port `in` of the node `Greeting` (**Input**). This notation is used on every page of the handbook. `${card.title}` is a reference: when the node runs, it is replaced by the title of the card. References are explained in [Variables and references](variables-and-references.md).

## 4. Make a first pipeline

1. Open **Pipeline** and press **New pipeline**. Name it `First pipeline`. It is born with a Trigger and a Complete, connected.
2. Add a **Stage** (cluster Structure, from the `+` menu). Press the `+` in the header of the stage and choose **Action**.
3. Connect the parts so that the card walks from the Trigger through the stage and its action to the Complete. A stage has four ports; the labels are in the table.
4. Double-click the action. Its settings let you choose the definition: pick `Hello`.

| Port as written on this page | Label in the editor |
|------------------------------|---------------------|
| `Trigger.out` | Next |
| `Stage.start` as a target | Start |
| `Stage.start` as a source | First action |
| `Stage.end` as a target | End |
| `Stage.end` as a source | Next |
| `Action.in`, `Action.pass` | Input, On Pass |
| `Complete.in` | Input |

```text example=first-pipeline
Trigger.out -> Stage.start
Stage.start -> Hello.in
Hello.pass -> Stage.end
Stage.end -> Complete.in
```

You do not have to publish anything for a first run. Until something is published, the draft runs.

## 5. Start the pipeline on the card

Open the card from the board. On its left the window lists **Pipeline**, **Stage** and **Action**: where the card is to start. When the instance has one pipeline only, the entries are already filled in with that pipeline, its first stage and its first action. Otherwise pick them. Then press **Start processing** in the footer.

While the run works, the card is locked: you cannot move it, give it another parent or delete it, and the button reads **Stop processing**. A run of this size ends at once. Open the **History** tab: it lists execution 1, started by you, with its status. Open the execution to see its steps. The step **Greeting** has this output:

```text expected=hello step=Greeting
{"message":"Hello from Write the release notes"}
```

The output of an Edit Fields node in Mapping mode is the variables it set, as one line of JSON. Press **Start processing** again and the history gets execution 2: every start is recorded, and the run of the card is the state of the latest one.

## 6. When it does not work

Look in this order:

1. **The button is grey, or the message says "Choose a pipeline first".** The button stays grey until the entries Pipeline and Stage are both set.
2. **The start is refused with "The start was refused: the card has no value for a field the pipeline needs".** The pipeline reads a field of the card that is empty. The entry **Needed fields** on the card names it. Fill it in and start again.
3. **The button says "Emergency stop is on: processing is stopped".** The global emergency stop is on. Nothing starts until it is switched off.
4. **The run is `failed`.** Open the **History** tab of the card, then the failed execution, then the step with the red outcome. Its **Reason** says what went wrong, in words, and names the reference or the setting. The page **Executions** lists the executions of all cards, newest first, with filters; it is the place to look when you do not know which card failed.
5. **The run is `done` but nothing seems to have happened.** An action that is not linked to an action definition passes at once and leaves no step. Open the action in the pipeline and choose its definition.
6. **A node says it cannot run code.** A Code node needs the runner of the instance, and an instance without an access token refuses the nodes that run code. That is a setting of the instance, not of your pipeline.

## Where to go next

- [Board and cards](board-and-cards.md): lanes, status, labels, pins, parents and children, search and archive.
- [Variables and references](variables-and-references.md): how a node reads the card and the results of earlier nodes.
- [Edit Fields in three modes](edit-fields.md) and [The Code node](code-node.md): the two nodes that make data.
- [Lists and loops](lists-and-loops.md): do something for every entry of a list.
- [Pipelines and the pipeline editor](pipelines.md): the reference chapter for everything from the first stage to publishing.
- [Task index](task-index.md): "I want to ..." and the page that answers it.
