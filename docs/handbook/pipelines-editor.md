---
id: pipelines-editor
title: The pipeline editor
summary: The screen where a pipeline is drawn - its toolbar, canvas, add menu and node windows - how changes are saved, how it follows a link to an action definition and back, and what it tells you when something else changed the draft.
order: 520
since: 0.1.0
tags: [editor, canvas, toolbar, node window, auto save, draft, add menu, back link, zoom]
---

# The pipeline editor

The pipeline editor is the page where you draw a pipeline: stages, the actions inside them and the connections that say in which order things run. It is one page for pipelines and for action definitions; this chapter describes what is special about a pipeline. How to move, connect, select, copy and undo on the canvas is explained in the chapter about the graph editor.

Open a pipeline with **Open** on the [pipelines page](pipelines-page.md), or by pressing **Create** there, which opens the new pipeline at once.

## The parts of the screen

| Part | What it is |
|------|------------|
| Toolbar | A bar above the canvas, labelled **Pipeline tools**. |
| Canvas | The drawing area (labelled **Pipeline canvas**). The nodes and their connections are on it. |
| `+` button | At the lower left of the canvas, labelled **Add to the canvas**. It opens the menu of nodes. |
| Shield | A button next to the `+` that shows the guards attached to the pipeline itself; it is there only when the pipeline has guards. Guards have their own chapter. |
| Node window | A window with the settings of one node. Opened by double-click or Enter on a node. |

### The toolbar

From left to right:

- **All pipelines**: back to the list.
- A back link such as **Back to pipeline**: shown only when you came here from another editor (for example from the **Edit** button of a node that links to something). It returns you to where you were.
- The **publication mark**: `Draft` or `v3 published`. It is a button while there is something to publish or discard; see [Draft, versions and publishing](pipelines-versions.md).
- The two tabs **Definition** and **Mapping** (labelled **View of the graph**). The editor opens on **Definition**; the choice is not stored. While **Mapping** is shown, the two buttons **Undo mapping change** and **Redo mapping change** appear beside the tabs.
- On the right: the buttons **Zoom out** (shown as a minus) and **Zoom in** (a plus) with the zoom in percent between them, and **Fit**, which shows the whole pipeline.

### The add menu

The `+` button opens a menu with a field **Search nodes…**. A pipeline offers only the nodes that exist at the pipeline level: in the group **Structure**, **Stage** and **Pipeline**, and in the group **Flow** the **If**, the **Switch** and the **Timer**, which stand on the line between the stages. An **Action** is made from inside a stage, with the `+` in its header (**Add to stage**) or with the **New** button of the window of the stage. The Trigger and the Complete are there from the start and cannot be added a second time. Everything else, the nodes that do work, is added in the editor of an action definition.

An If or a Switch made with this menu stands **on the line**: connect the end of a stage (or the Next of the Trigger or of a Pipeline node) to its input, and each of its outputs to the stage it leads to (the **Start** of that stage), to a Pipeline node, to another If or Switch, or to the **Complete**. The outputs are the same as in a stage (**Pass** and **Not pass**; the cases and **Else** of a Switch). A line that is released on the empty canvas, dragged from such an output or from the end of a stage, offers the same kinds. An If or a Switch of the line never leads into a stage's actions, and the actions of a stage never lead out of it except by its **End**: the editor refuses such a line. A **Timer** made with this menu is placed the same way and has one output, **Next**, which may stay unconnected: the run ends there as done. What an If, a Switch or a Timer does is in [The way through a pipeline](pipelines-order.md).

A search that finds nothing says "No node matches."

### The node window

Double-click a node, or select it and press Enter. The window is titled with the kind and the name of the node, for example `Stage – Prepare`. Its settings are described node by node in [The nodes of a pipeline](pipelines-nodes.md). The window of the Trigger has two registers, **Inputs** and **Dry run** (see [Dry run and observe mode](pipelines-dry-run.md)); the window of another node shows its settings.

A window that holds changes that are not saved yet asks "Discard changes?" when you close it, with "What you changed in this window is not saved and will be lost." and the button **Discard**. When the server refuses a change, the window says "The changes could not be saved."

## The Mapping tab

**Definition** is the canvas as the other sections describe it. **Mapping** draws the same nodes at the same places and shows, as dotted lines, which node reads a value that another node leaves: from an action or Pipeline node to the **Inputs** of another action or Pipeline node, or to the **Outputs** of the **Complete**. In this tab the connections and ports of the flow do nothing, so you cannot change the order by accident. You make, edit, move and remove a mapping with an anchor and a picker, and you can undo it. What the tab does, what a line says when it is wrong and what is different in a pipeline is in [The Mapping tab](graph-editor-mapping.md#in-a-pipeline).

A placed action or Pipeline node is shown in this tab, and in the lists of references, by the name of its definition or of the called pipeline, with a number after it when the same one is placed more than once. The tab changes the **draft**, like everything else here, and it says nothing about the order of the nodes.

## Every change is saved at once

The editor saves each change as you make it: adding a node, connecting, moving, changing a setting. There is no **Save** for the graph and no unsaved graph. What you change is the **draft**. A published version stays as it was until you publish.

Text you have typed into a field and not left yet is saved first when you press **Publish**.

## Actions and definitions: a link and back

An action does not hold its work; it links to an **action definition**. In the window of an action the choice **Definition** lists the definitions; **New** asks for a name ("New action"), creates a definition, links it and takes you to its editor; **Edit** goes to the editor of the linked definition. The address carries where you came from, so the toolbar of that editor has a back link **Back to ...** that returns you to this pipeline. The same holds for a Pipeline node and the pipeline it calls.

The definition is shared. A change to it is a change for every action that runs it, in every pipeline.

## When the draft changes under you

A draft can change while you look at it: you have the pipeline open in two tabs, or someone uses the API or the assistant. The editor then shows "The draft was changed by NAME." with **Refresh**, which reads the pipeline again. Each such change is also in the tab **Changes** of the pipeline on the pipelines page, with who made it.

When a change you make takes connections away (for example switching an action's error output off while something is connected to **On Error**), the editor says what it did: "Disconnected 1 connection (Flow › Stage 1 › Action)." and draws the graph anew.

## Typical mistakes

| What you see | Cause and cure |
|--------------|----------------|
| "This pipeline or action does not exist." | The address names a pipeline that was deleted or renamed away. Go to **All pipelines**. |
| "The editor could not be loaded." | The server did not answer. Reload the page. |
| "The trigger, the output and the end cannot be deleted." | The Trigger and the Complete are part of every pipeline. |
| Your edit is not what runs | You edited the draft; the pipeline has a published version. Publish. |
| The check says a stage "is not part of the pipeline" | No line from the Trigger leads to the stage, so it never runs. Connect it, or delete it. |
| The check says a stage or a node "is led to from" two nodes | Two ways of an If or a Switch end in the same node. It is allowed and runs once, whichever way was taken; connect each way to its own stage if the stage reads the result of an action of one way only. |

## Limits

- There is no limit on the number of nodes; the number of **Steps per execution** of a run is limited (see [The way through a pipeline](pipelines-order.md)).

## Related pages

- [The nodes of a pipeline](pipelines-nodes.md)
- [The Mapping tab](graph-editor-mapping.md)
- [Draft, versions and publishing](pipelines-versions.md)
