---
id: graph-editor
title: Graph editor
summary: The canvas on which a pipeline and an action definition are drawn - its screen, nodes, connections, keys, saving and the text notation that this handbook uses for a drawing.
order: 600
since: 0.1.0
tags: [graph editor, canvas, editor, nodes, connections, ports, plus menu, shortcuts, notation]
---

# Graph editor

The **graph editor** is the screen on which you draw. Two kinds of drawing use it, and it works the same for both:

- a **pipeline**: a Trigger, **stages** that follow each other and the Complete node at the end. Inside a stage sit **actions**;
- an **action definition** (a drawing of **execution nodes**): a Trigger, the nodes that do the work and an Output.

Open a pipeline from the list of pipelines (the link **All pipelines** in the toolbar leads back to it) and an action definition from the list of actions (**All actions**). This chapter explains the editor itself. What a pipeline, a stage, a version and a start are belongs to the chapter on pipelines; what an action definition is belongs to the chapter on actions; what each node kind does and which settings it has belongs to the chapters on the node kinds. The pages of those chapters are not linked here yet; they are named in plain text.

## The words of this chapter

| Word | Meaning |
|------|---------|
| Canvas | The large area in the middle of the editor on which nodes and connections are drawn. |
| Node | A box on the canvas. In a pipeline editor a node is a stage, an action, a Pipeline node (it starts another pipeline), the Trigger or the Complete node. In an action editor a node is an execution node. |
| Port | A small dot on the edge of a node. An **input** port receives a line, an **output** port sends one. Each port has a label, for example **On Pass**, and a stored name, for example `pass`. |
| Connection | A line from an output port to an input port. It says: when this node is done, go on there. |
| Fixed node | A node that comes with the drawing and cannot be added or deleted: the Trigger and the Complete node of a pipeline, the Trigger and the Output of an action definition. |
| Draft | The state of the drawing that you are editing. The editor saves every change into the draft at once. |

## The pages of this chapter

- [The editor screen](graph-editor-screen.md): the toolbar, the canvas, the status bar in the corner, the **+** menu with its groups and the windows.
- [Working with nodes](graph-editor-nodes.md): add, select, move, rename, copy, paste, duplicate, delete; the card of a node and its settings window.
- [Connections and ports](graph-editor-connections.md): draw and remove a connection, the kinds of line, and which connections the editor refuses.
- [Keyboard and mouse](graph-editor-keys.md): every key and every mouse action the canvas knows, and what a finger can do.
- [Saving, drafts and the check](graph-editor-saving.md): what is saved when, changes made elsewhere, the check before publishing and what it says.
- [The text notation](graph-editor-notation.md): how a line such as `Trigger.out -> Note.in` maps to the canvas, with an example that runs.

## I want to ...

| I want to ... | Page and section |
|---------------|------------------|
| Find the **+** button, the zoom buttons or the status of the draft | [The editor screen](graph-editor-screen.md), section "The toolbar" |
| Find a node kind in the **+** menu | [The editor screen](graph-editor-screen.md), sections "The + menu" and "Which nodes each editor offers" |
| Move, copy, paste or delete several nodes at once | [Working with nodes](graph-editor-nodes.md), sections "Select" and "Copy, cut, paste, duplicate" |
| Change a setting of a node | [Working with nodes](graph-editor-nodes.md), section "The settings window" |
| Draw a connection or remove one | [Connections and ports](graph-editor-connections.md), sections "Draw a connection" and "Remove a connection" |
| Know why a port will not take my line | [Connections and ports](graph-editor-connections.md), section "What the editor refuses" |
| Attach a tool to an agent | [Connections and ports](graph-editor-connections.md), section "Kinds of connection" |
| See and change which node uses a value of which | [The Mapping tab](graph-editor-mapping.md) |
| Look up a shortcut | [Keyboard and mouse](graph-editor-keys.md) |
| Know whether I must press Save | [Saving, drafts and the check](graph-editor-saving.md), section "Everything is saved at once" |
| Understand the message of the check | [Saving, drafts and the check](graph-editor-saving.md), section "The check" |
| Read a pipeline written as `Node.port -> Node.port` | [The text notation](graph-editor-notation.md) |

## What is not in the editor

The editor has no undo and no redo, except for the changes of the [Mapping tab](graph-editor-mapping.md): a deleted node is gone (copy a node before you delete it if you may want it back). It has no mini map. The search of the **+** menu looks for node kinds, not for the nodes already on the canvas.

Related: [Variables and references](variables-and-references.md) explains the `${...}` references that the settings of a node take; [Getting started](getting-started.md) builds a first action and a first pipeline step by step.
