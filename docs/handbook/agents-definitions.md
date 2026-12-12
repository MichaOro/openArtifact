---
id: agents-definitions
title: The agents page and the agent editor
summary: List, create, edit, publish and delete agents, with draft, versions, going back, the Active switch, where an agent is used, the quick test and the messages that refuse a publish.
order: 1110
since: 0.1.0
tags: [agent, agents page, editor, draft, publish, versions, active, used by, quick test]
---

# The agents page and the agent editor

An agent is defined once and used by many Agent nodes. The definition lives under **Pipeline > Agents**. This page explains the list, the editor, and how a change gets from the draft to the runs.

## The list

The page shows every agent as a card or a row, with a chip for its state: **Active** or **Inactive**, **Not published** or `vN published`, and **Draft has changes** when the draft differs from the published version. Above the list:

- **Search agents** looks in the name, the description, the tags, the start of the user prompt, the provider and the model (also as a card shows them, `liteLLM · small`).
- **Filter** opens a panel with the **Tags** of the Agents page (with a search over them) and the **Status**: **All**, **Published** (the published version equals the draft) or **Unpublished** (never published, or the draft has changes). Two ticked tags show only the agents that carry both, and the status combines with them. **Reset** takes the search and the filters away.
- The order is **Name A–Z** unless you choose another: **Name Z–A**, **Created, newest first**, **Created, oldest first**, **Changed, newest first** or **Changed, oldest first**.
- The search, the filters and the order are part of the address, so a reload, **Back** and a link keep them. The page remembers the order you chose last and starts with it when the address names none; **Reset** keeps the order.

The first tag of an agent stands on its card, the others behind **+N**; a click on a tag shows only the agents with that tag, a second click shows them all again. **Manage tags**, beside **New agent**, opens the window **Agent tags** to add, rename and delete the tags of the page.

A click selects an agent and shows its panel on the right, with the tabs **Overview** (the prompts, the settings it sets itself and all its tags; a click on a tag filters the list by it), **Usage**, **Versions** and **Changes**. A double click, or the pencil, opens the editor. The bin deletes an agent that no node refers to.

## Make an agent

1. Choose **New agent**, type a **Name** (up to 100 characters, unique) and optionally a **Description** (up to 2000 characters) and **Tags** (**Choose tags** lists the tags of the Agents page; **Manage tags…** at its end adds one), then **Create**. The editor opens on the new agent. **Properties** in the panel changes the name, the description and the tags later.
2. Write the **User prompt** on the tab **Prompts**.
3. Open **Options** on the right, switch on what you need (see below) and fill it in.
4. Choose **Publish**.
5. Add an **Agent** node to an action and choose the agent ([The Agent node](node-agent.md)).

A name that exists already is refused:

```text expected=err-name-twice
An agent named "Triage" exists already
```

At most 500 agents exist (`At most 500 agents`).

## The editor

The header holds the name and the description (edited in place, or with the pencil **Edit name and description**), the chips, and the three buttons **Save draft**, **Discard draft** and **Publish**. Under it a list **What publishing would refuse** names what is wrong with the draft while there is something.

Four tabs hold the content. **Prompts** and **Versions & use** are always there; the others appear when you switch them on under **Options** (closed whenever the page opens):

| Option | What it switches on |
|---|---|
| **System prompt** | A second field below the user prompt. Switched off, the text is kept but not sent. |
| **Inputs** | The tab **Inputs** ([Inputs of an agent](agents-inputs.md)). Switched off, the agent has no inputs and the saved ones are kept. |
| **Runtime & Limits** | The tab **Runtime & Limits**: the runtime, **Model configuration** and **Execution limits**. Switched off, the defaults apply and the saved values are kept. |
| **Quick test** | A card on the right that shows the prompts filled with example values. Not saved: it is off whenever the page opens. |

A switched-off area is kept in the draft but **not in effect**. The switches are saved with the draft, except **Quick test**.

On the right, **Status & info** shows the **Active** switch, the **Version** (`vN published` or `Not published`), the **Draft**, **Used by** (how many nodes use the agent), **Created** and **Updated**.

The prompts, the answer format and the settings of the tab **Runtime & Limits** are explained where they matter: the prompt in [Agents and prompts](agents-and-prompts.md), the answer format in [The answer of an agent](agents-answer.md), the limits in [The loop of an agent](agents-loop.md), the model in [Models and how one is chosen](llm-providers-models.md). The editor and the application take a prompt up to the content length: the application stores up to 100,000 characters by default ([Numeric limits](references-limits.md)).

## Draft, publish and versions

You edit the **draft**. **Save draft** keeps it; nothing a run uses changes yet. **Discard draft** goes back to the published version, after you confirm. **Publish** checks the draft and makes it the next numbered **version**. A version is never changed. Runs that start from then on use it; a run that is already running keeps the version it started with. A node always runs the newest published version: it never pins a number.

The line under the buttons says where you are: `The draft is saved. Nothing is published yet: publish it to make the agent usable.`, or `The draft is saved and differs from the published version 2. Executions keep using version 2 until you publish.`, or `The draft equals the published version 2.` **Publish** is on only while the draft differs from what is published.

**Going back.** On **Versions & use** the versions are listed, newest first, with **Show version N** (a read-only window with the prompts, the inputs and the settings of that version). **Publish again** in that window makes a **new** version with the content of the old one; the history stays as it is, and the numbers only count up.

### What publishing refuses

A draft can be saved with anything in it. **Publish** refuses it, and lists everything it found, when:

```text expected=err-publish-empty
The user prompt is empty
```

```text expected=err-publish-unknown-input
User prompt: ${input.zzz} is not a declared input (this agent declares no inputs: declare one on the agent, then map it in the node)
```

```text expected=err-publish-system-empty
The system prompt is switched on but empty
```

A prompt that uses `${node...}`, `${var...}`, `${loop...}` or `${secret:...}` is refused too: an agent is independent of the nodes of a pipeline, and what a node produced reaches the prompt through an input the node maps ([Inputs of an agent](agents-inputs.md)). A provider that does not exist, or a model that is not switched on for it, is refused as well ([Models and how one is chosen](llm-providers-models.md)).

An agent **without** a provider and a model can be published: whether one can be found is checked when a node runs.

## Active

The switch **Active** decides whether the agent may run. An **inactive** agent is not run: every Agent node that points at it fails when its execution starts, until the agent is active again:

```text expected=err-inactive
Agent "Triage" is inactive
```

An execution that is running when you switch it off is not affected. To end it at once, stop the run.

## Where an agent is used

**Used by** (on the tab **Versions & use**, in the panel **Usage** and in the line of the status card) lists every Agent node that runs the agent, with its action as a link. A node can be **Not published yet** (its action's published version does not have it, so runs do not use it) or **Only in published version vN** (the node was taken out of the draft, but runs still use it until the action is published again), and shows how many settings it overrides.

**Open** shows the node in its action. **Remove reference** takes the agent out of that one node (after you confirm); the next execution of that node fails until it is given an agent again.

## Delete

An agent that an Agent node refers to cannot be deleted. The bin is blocked with `N agent nodes refer to this agent: remove them to delete the agent.` and the application answers with the places:

```text expected=err-delete-used
1 agent node refers to this agent: "Ask" in action "Answer"
```

Remove the references, then delete. Deleting an agent deletes all its versions and cannot be undone.

## Quick test

Switch on **Quick test** under **Options**, give the inputs example values and choose **Run preview**. The card shows the prompts as they would be sent, with the values and the card fields filled in, and lists inputs that are missing. **No request is sent to a model.** An input that comes from the artifact uses an example text; a reference to another node's result shows as pending.

## Related pages

- [The Agent node](node-agent.md) and [Inputs of an agent](agents-inputs.md).
- [Draft, versions and publishing](pipelines-versions.md) for the same ideas in pipelines.
