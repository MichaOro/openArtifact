---
id: graph-editor-nodes
title: Working with nodes
summary: How to add, select, move, rename, copy, cut, paste, duplicate and delete nodes on the canvas, what a node card shows and how its settings window and setting levels work.
order: 620
since: 0.1.0
tags: [graph editor, nodes, add node, select, move, rename, copy, paste, duplicate, delete, settings, caption, levels]
---

# Working with nodes

Everything on this page acts on the nodes of the canvas. Every change is saved into the draft at once; there is no Save button (see [Saving, drafts and the check](graph-editor-saving.md)). The keys are listed in [Keyboard and mouse](graph-editor-keys.md).

## The card of a node

A node is drawn as a small card:

- the **name** in bold, cut with an ellipsis when it is long (the whole name is the tooltip);
- under it a small **caption**: a short line that the kind of node writes from its settings, for example `GET example.org/hook` for an HTTP request, `Python · ` and the first line of the code for a Code node, or `30 s` for a Timer. A text in the caption is cut after 40 characters. A node without such a line shows the name of its kind when the name differs from it;
- the **ports** as dots on the edge of the card, with their labels as tooltips;
- a muted **number** before the name when the same action definition is placed more than once in a pipeline;
- a **pin** when the node has mock data that a dry run uses, and a **shield** when a guard watches the node.

An **action** in a pipeline and a **Pipeline** node are named by what they link to, so they cannot be renamed; until something is chosen their caption reads **Empty action** or **No pipeline chosen**.

When the pointer is over a node, or the node is selected, a small bar appears under it with two buttons: the bin (**Delete**) and **More actions**, which opens the menu of the node. The fixed nodes have no bin.

## Add a node

1. Press **+** in the corner of the canvas and pick a kind (see [The editor screen](graph-editor-screen.md)). In a pipeline editor an **Action** is added with the small **+** on a stage: **Add to stage**, **Action**.
2. The node appears on the canvas, selected, and the view moves just far enough to show it. It is not connected.
3. A **tool** (a kind in the groups **Agent tools** and **Agent MCP**) is attached at once to the agent that is selected (or to the agent of the selected tool, or else to the last agent), and hangs below it. Without an agent it is placed like any node.

A second way is to drag a line from a port and let go on empty canvas: the menu opens at the pointer with the kinds that fit that port. See [Connections and ports](graph-editor-connections.md).

New nodes get the name of their kind, for example **If**. Names are not forced to be unique, but a reference that names a node by its name needs a name that no other node has: the check says so ([Variables and references](variables-and-references.md) lists the messages).

## Select

- A click selects one node. A click on empty canvas selects nothing.
- **Shift** and click adds a node to the selection or takes it out again.
- Press on empty canvas and drag: a frame follows the pointer and selects every node it touches. A stage is selected only when the frame holds it whole. With **Shift** the frame adds to the selection.
- Several selected nodes are moved, copied and deleted together. A click on one of them selects that one alone.

## Move and resize

Drag a node with the pointer. A node settles level with the port it is connected to, and on the edges, centres and equal gaps of other nodes, when it comes within a few pixels; a thin dashed guide shows the alignment. Hold **Alt** while dragging to switch that off. With the focus on a node, the arrow keys move it by 8 units, **Shift** with an arrow by 32.

An action stays inside its stage, and the stage grows when an action is moved to its edge. A stage has three grips: at the right edge, at the bottom edge and at the corner. Drag one to change the size; the stage never gets smaller than its actions need. A double click on a grip (or **Enter** or **Home** with the focus on it) fits the stage to its actions; the arrow keys on a grip change the size by 10 units, with **Shift** by 40.

A position is stored when you let go. Positions lie between -1,000,000 and 1,000,000.

## Rename

Open the menu of the node and choose **Rename**, or press **F2** with one node selected. A small window **Rename** (for example **Rename if**) asks for the new name. The name has 1 to 255 characters. The settings window also has the name at its top, in a field called after the kind (for example **If name**). A node that is named by what it links to cannot be renamed; the menu says "This node is named by what it links to". With several nodes selected it says "Select one node to rename it".

A node has no separate description field and cannot be switched off; a node that should not run is removed, or left unconnected.

## The menu of a node

A right click on a node (press and release without moving), or **More actions** under the node, opens its menu:

| Entry | Key | Meaning |
|-------|-----|---------|
| **Edit** | Enter | Open the node. A node that links to an action definition or to a pipeline opens that one in its own editor. |
| **Settings** | | Only for action and Pipeline nodes: the settings of the link itself. |
| **Rename** | F2 | See above. |
| **Copy** | Ctrl+C | Copy the selected nodes. |
| **Cut** | Ctrl+X | Copy, then delete without a question. |
| **Duplicate** | Ctrl+D | Copy and paste in one step. |
| **Add guard** | | Only where a guard may watch the node. |
| **Delete** | Del | Delete after a question. |

An entry that cannot be used is dimmed and says why; with several nodes selected **Edit** says "Select one node to edit it". The Trigger, the Output and the Complete node are fixed: "The trigger, the output and the end are part of the graph".

## Copy, cut, paste, duplicate

**Copy** (Ctrl+C) takes the selected nodes and the connections between them; a stage takes its actions along. A tool copied without its agent remembers the agent it hung on and attaches to it again when it is pasted into the same drawing. The message is "1 node copied. Paste with Ctrl+V." (or "3 nodes copied. ...").

**Paste** (Ctrl+V) makes new nodes, with new names that stay unique: "Fetch copy", "Fetch copy 2". They are placed 40 units further for every paste of the same copy. A reference inside the copied nodes to another copied node follows the copy. The copy is kept in the browser, so you can paste into another editor of the same browser. Two limits apply:

- Only kinds that the target editor offers are pasted. What is left out is named: "Execute Command cannot be added here and was left out." (or "... cannot be added here." when nothing was pasted).
- An action without its stage is pasted into the selected stage. Without one the editor says "Select a stage to paste the actions into."

With nothing copied, Ctrl+V says "Nothing copied yet: select a node and press Ctrl+C." The fixed nodes are never copied: "The trigger, the output and the end cannot be copied."

## Delete

Delete asks first: `Delete if "Check"? Its connections are removed too.` For a stage it adds how many actions go with it ("and its 2 actions"); for several nodes it says "Delete 3 nodes? Their connections are removed too." The fixed nodes cannot be deleted: "The trigger, the output and the end cannot be deleted." (the server says "The trigger of a pipeline stays"). There is no undo.

## The settings window

A double click on a node, **Enter** on a focused node, or **Edit** in the menu opens the **settings window**. Its title is the kind. At the top are the icon, the name field and the caption; below are the settings of the kind, in one or two columns: **Definition** (what the node is made of) on the left and **Behaviour** (how it runs) on the right. Each setting has a **level**:

| Level | Shown |
|-------|-------|
| Core | Always. |
| Optional | Once it has a value of its own; before that it is offered in the menu **Add setting**. A setting you remove goes back to its default. |
| Advanced | Folded under **Advanced**; the fold is open while one of its settings has a value. |

The window has no Save button: a one-line field is saved when you leave it or press **Enter**, a multi-line field when you leave it or press **Ctrl+Enter**, and a choice, switch or checkbox the moment it changes. Closing the window saves what is typed. Where a setting has an **(i)** after its label, that is the help text of the setting. Many nodes have the optional setting **If the node fails** (values **Stop the run**, **Continue**, **Error output**); with **Error output** the node gets its **On Fail** port.

Three kinds, **If**, **Switch** and **Edit Fields** (**If** and **Edit Fields** since 0.3.0), open a **node window** instead: a title such as **If - Check**, two registers (the first is the kind's own, the second is **Settings**) and the buttons **Add guard**, **Delete**, **Cancel** and **Done**. Nothing is saved there until you press **Done**; **Cancel**, **Escape** or a click beside the window asks **Discard changes?** when something changed.

The registers **Dry run** and **Mock**, the guards of a node and the settings of each kind are explained in the chapters on dry runs, guards and the node kinds.
