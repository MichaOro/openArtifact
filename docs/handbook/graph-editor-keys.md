---
id: graph-editor-keys
title: Keyboard and mouse
summary: Every key and mouse action of the graph editor canvas - select, move, zoom, pan, copy and paste, delete, the + menu and the settings fields - and what a touch screen can do.
order: 640
since: 0.1.0
tags: [graph editor, shortcuts, keyboard, mouse, touch, zoom, pan, ctrl+c, ctrl+v, f2, delete, escape]
---

# Keyboard and mouse

This page lists what the canvas binds. Apple keyboards use **Cmd** where this page says **Ctrl**. There is no undo and no redo for the canvas; the changes made in the [Mapping tab](graph-editor-mapping.md) are the exception (**Ctrl+Z**, **Ctrl+Shift+Z** or **Ctrl+Y** there, nothing else).

## Mouse

| Action | Result |
|--------|--------|
| Click a node | Selects it alone. |
| **Shift** and click a node | Adds it to the selection, or takes it out. |
| Click empty canvas | Selects nothing. |
| Drag a node | Moves it, and the other selected nodes with it. |
| **Alt** while dragging a node | No snapping to other nodes and ports. |
| Drag on empty canvas | Draws a frame and selects the nodes it touches (a stage only when the frame holds it whole). |
| **Shift** and drag on empty canvas | The frame adds to the selection. |
| Drag from a port | Draws a connection. See [Connections and ports](graph-editor-connections.md). |
| Click a connection | Selects it and shows its bar (**Change line style**, **Delete connection**). |
| Double click a node | Opens it: its settings window, its node window, or the action definition or pipeline it links to. |
| Drag a stage grip | Changes the size of the stage. A double click on a grip fits it to its actions. |
| Right button, press and drag | Moves the view. This is the only way to pan with the mouse. |
| Right button, click on a node | Opens the menu of the node. |
| Mouse wheel | Zooms around the pointer. |

The browser's own context menu is switched off on the canvas.

## Keyboard on the canvas

Tab moves the focus from node to node; in the Mapping tab it reaches the lines too, node by node from the top left. These keys act on the node that has the focus, or on the selection:

| Key | Result |
|-----|--------|
| **Arrow keys** | Move the focused node by 8 units; with **Shift** by 32. |
| **Enter** | Opens the focused node. |
| **Delete** or **Backspace** | Deletes the focused node (after a question), or the selected connection. |
| **F2** | Renames the selected node (one node only). |
| **Ctrl+C** | Copies the selected nodes. |
| **Ctrl+X** | Cuts them: copy, then delete without a question. |
| **Ctrl+V** | Pastes the copy. |
| **Ctrl+D** | Duplicates the selected nodes. |
| **Space** | In the Mapping tab: selects the focused node and moves the focus to its list of lines. |
| **Escape** | Cancels a connection that is being drawn; closes the **+** menu; in the Mapping tab lets go of the selected node. |

**Ctrl+C**, **Ctrl+X**, **Ctrl+V**, **Ctrl+D** and **F2** work wherever the focus is, except in a text field, a selection list or a button, inside the mapping explorer, while a menu is open and while a window is open. Pressing **Delete** in a text field deletes text, not the node.

On the focused grip of a stage the arrow keys change the size by 10 units (**Shift**: 40), **Enter** or **Home** fits the stage to its actions.

## Keyboard in the + menu

**Enter** on the **+** button opens the menu and puts the cursor in the search field. **ArrowDown** and **ArrowUp** move through the entries, **Enter** in the search field adds the first match, **Escape** closes the menu and returns to the **+** button.

## Keyboard in the settings

- A one-line field is saved on **Enter** or when you leave it. A multi-line field is saved on **Ctrl+Enter** or when you leave it; **Enter** is a new line. A choice is saved when it changes.
- Typing `${` in a text setting opens the list of references; **Ctrl+Space** inside an open `${` opens it again. **ArrowDown** and **ArrowUp** move, **Enter** or **Tab** insert, **Escape** closes. See [Variables and references](variables-and-references.md).
- In a code field **Tab** indents. To leave the field with the keyboard press **Escape**, then **Tab**.
- A list in a setting (the conditions of an If node, the fields of an Edit Fields node) is reordered by dragging its handle, or by focusing the handle and pressing **ArrowUp** or **ArrowDown**.
- In the node window, **Escape** asks to discard changes when there are some.

## The zoom buttons

**−** and **+** in the toolbar zoom by a factor of 1.2 around the centre; **Fit** shows every node. The zoom stays between 25% and 200%.

## Touch

The canvas uses pointer events, so a finger works like the left mouse button: touch a node to select it, drag it to move it, drag from a port to draw a connection, and use **More actions** under a selected node, then **Edit**, to open it. There are no gestures of their own: no pinch to zoom and no two-finger pan. Zoom with the toolbar buttons and **Fit**. Because the view moves only with the right mouse button, a touch screen cannot pan the view of a large drawing; use **Fit** and the zoom buttons. Lists of rows in a setting have drag handles; the rows of the Edit Fields node and the rules of a card also have buttons **Move up** and **Move down** (named for the row) for a screen without a drag.
