---
id: graph-editor-screen
title: The editor screen
summary: The parts of the graph editor screen - toolbar, canvas, the status bar in the corner, the + menu with its groups and the kinds each editor offers, and the windows the editor opens.
order: 610
since: 0.1.0
tags: [graph editor, toolbar, canvas, plus menu, zoom, status bar, menu groups, windows]
---

# The editor screen

This page names the parts of the screen so that the other pages can say where to click. The pipeline editor and the action editor have the same parts.

## The title

The name of the pipeline or of the action definition is the title of the page, in the header. Click it to rename it in place: the field is called **Pipeline name** or **Action name**. A change of the name changes the address of the editor, which is made from the name.

## The toolbar

The toolbar sits above the canvas. From left to right:

| Part | What it does |
|------|--------------|
| **All pipelines** (in an action editor **All actions**) | A link to the list. |
| **Back to ...** | Shown only when you came from somewhere: from a node of a pipeline (**Back to** the name of that pipeline, it selects the node again), from the **Used by** list of an agent (**Back to** the name of the agent) or from a guard (**Back to** the name of the guard). Without such a start it stays hidden. |
| The state of the draft | A small mark: **Draft** (nothing is published, or the draft differs from the published version) or **v3 published** (the number is the published version, and the draft equals it). While there is something to do it is a button that opens a small window with **Publish** and **Discard draft**. See [Saving, drafts and the check](graph-editor-saving.md). |
| **−**, a percentage, **+** | Zoom out, the zoom now (starts at 100%), zoom in. Each press changes the zoom by a factor of 1.2. |
| **Fit** | Zooms and moves so that every node is visible. It never zooms in beyond 100%. |

The zoom goes from 25% to 200%. The mouse wheel zooms too, around the pointer, by a factor of 1.1 per notch.

## The canvas

The canvas is the large area under the toolbar. It is named **Pipeline canvas** or **Action canvas** for screen readers. Nodes sit on it and connections run between them. A new editor starts at 100% with a small margin at the top left; the view moves by dragging with the right mouse button (see [Keyboard and mouse](graph-editor-keys.md)).

## The status bar in the corner

At the top right of the canvas is a small row of round buttons. Only the active ones are shown, in a fixed order, and the **+** is always the last one:

1. The eye of the observe mode (pipeline editor only). Observe mode is explained in [Dry run and observe mode](pipelines-dry-run.md).
2. The shield of the guards of this drawing. It appears once at least one guard is attached; its tooltip says how many ("1 guard configured"). Guards have [their own chapter](guards.md).
3. The **+** button (tooltip **Add**, name **Add to the canvas**): the menu of node kinds.

## The + menu

Press **+** to open a list with a search field on top. Without a search the kinds are in groups. The groups are, in this order: **Structure**, **AI**, **Agent tools**, **Agent MCP**, **Apps and data**, **Core**, **Data**, **Flow**. A group shows the number of its kinds; opening one closes the one that was open. A group with no kind in this editor is not shown.

- **Search**: type a part of the name of a kind (or of its stored kind name). The groups give way to one list of the kinds that match, each with its group on the right. A group name is not a search term. Nothing found says **No node matches.**
- **Keys**: **ArrowDown** and **ArrowUp** move through the list, **Enter** in the search field adds the first match, **Escape** closes the menu.
- A kind that is switched off on this installation (for example **Execute Command** when code nodes are not enabled) carries the tag **Switched off**; it can still be added and edited, but it fails when it runs.
- The entry **Guard** (group **Structure**) is not a node: it opens the guard window (see [Guards and automation](guards.md)).

A new node is placed to the right of the last step of the main line (the Trigger, the stages and the nodes that follow them) and is **not connected**: you draw its connections. A tool is the exception, see [Connections and ports](graph-editor-connections.md).

## Which nodes each editor offers

The **pipeline editor** offers **Stage** and **Pipeline** (group **Structure**) and the entry **Guard**, and the **If**, the **Switch** and the **Timer** (group **Flow**), which stand on the line between the stages. An **action** is not in the menu: it is added inside a stage with the small **+** on the stage, which offers **Action** and **Guard** (and the **If**, the **Switch** and the **Timer** that go between its actions). The menu of the stage is called **Add to stage**.

The **action editor** offers the following kinds:

| Group | Kinds |
|-------|-------|
| AI | Agent |
| Agent tools | HTTP Request, Execute Command Tool, Postgres Tool, SQLite Tool, Keenable Search, Hand Over Tool |
| Agent MCP | MCP Client, GitHub MCP, OpenArtifact MCP, Tavily Search |
| Apps and data | GitHub, Postgres, SQLite |
| Core | Execute Command, HTTP request, Code |
| Data | Edit Fields, Artifact, Build Context, Split List, Join List, Workbench |
| Flow | If, Switch, Timer, For Each, Repeat, Wait for children |

An action definition that a guard runs offers only the kinds that may be used in a guard; **SQLite** and **SQLite Tool** are offered there and nowhere else. In an action definition for pipelines they are refused: "A SQLite can only be used in a guard action". What each kind does is explained on the page of the kind.

The Trigger, the Complete node and the Output are never in the menu: they come with the drawing.

## The windows

The editor opens these windows on top of the canvas:

- The **settings window** of a node (title: the kind, for example **If**; or **Edit** with the kind and the name, for the nodes of the next section). See [Working with nodes](graph-editor-nodes.md).
- A small window to **Rename** a node, one to confirm **Delete**, and the **New** window that asks for a name when a node links to something new.
- The guard windows (**Add guard** and the guard editor).
- The window to add a credential, where a node asks for one.
- The question before a publish over messages of the check. See [Saving, drafts and the check](graph-editor-saving.md).

Help texts: a small **(i)** button after the label of a setting opens the explanation of that setting. Some settings open a longer help page in an overlay instead.
