---
id: graph-editor-mapping
title: The Mapping tab
summary: The second view of an action's editor - see which node hands a value to which, draw a mapping with a drag or the key M, edit, move and remove it, undo it, and what a broken reference looks like.
order: 645
since: 0.7.0
tags: [graph editor, mapping, mapping tab, picker, reference, undo, redo, anchor, drag, broken reference]
---

# The Mapping tab

The editor of an **action** has two views, the tabs **Definition** and **Mapping** in the middle of its bar. **Definition** is the editor as the other pages describe it: nodes, connections, the order in which the nodes run. **Mapping** shows the other thing: which node uses a value of which node. Both views have the same nodes at the same places, and the editor always opens on Definition.

A mapping is a [reference](variables-and-references.md) in a setting, for example `${node:Agent.output}` in the body of an HTTP node. The Mapping tab does not keep a second list: it reads the references that are in the settings and draws them, and what you do there writes the setting that holds the reference, nothing else. The text of the setting and the Mapping tab can never disagree.

Mapping says nothing about the **order**. Whether the node you take a value from runs before the node that uses it is a matter of the flow and is checked as before (see [Saving, drafts and the check](graph-editor-saving.md)).

## What you see

- A dotted line with an arrow goes **from the node whose value is used to the node that uses it**. Its label is the last part of the path (`output`, `status`); several references between the same two nodes are one line.
- A node that is mapped with no other node is **grey**, like a node that has not run yet. It stays fully usable.
- In this tab the flow connections and the round pins of Definition do nothing: you cannot start, change or delete a connection here.

Press, tap or use Enter on a line to **select** it. Its details open and list each reference of the line: the reference, the node and the setting where it sits, and what is wrong with it, if anything.

## Making a mapping

A node that leaves a value has a violet **anchor**. There are three ways to start:

1. Drag the anchor onto the node that should use the value.
2. Focus a node and press **M**.
3. Open the menu of a node (the **...** button or the right mouse button) and choose **Map a value from here...**.

A **picker** opens. On the left is the tree of the values of the first node, on the right the places of the second node that take a reference. Choose a value and a place; the result line shows what will be written. **Nothing is written before you press Map**, and Cancel, Escape or a change of the graph from outside close the picker without writing.

The reference is **added at the end** of the place, never written over what is there; a place that is empty gets it as its whole value, and a place that has a maximum length refuses a reference that would not fit and says so. The places are the text settings of a node, the rows of an agent's inputs and of Edit Fields (also a new row), the sides of an If or Switch condition, the values of the list changes of an Artifact node, the input files of a Code node (a file only) and the values of an Output node. In an Output node you can also choose **+ New output field**: the field gets a name made from the node and the value (`agent_output`, with `_2` if it exists), which you may change before you press Map. A new field changes what the action hands back; a pipeline that places the action sees it after the action is published again. Edit Fields in the JSON mode is not a target.

## Remove, edit and move

In the details of a line each reference has two buttons:

- **Remove** cuts that one reference out of its setting (and one space beside it). The rest of the text stays.
- **Edit** opens the picker with the value and the place already chosen. Change the value and the reference is replaced where it stands; change the place and it is **moved**, also to another node; or both. Before and after are shown, and nothing is written before you press **Change**. A move writes the new place first and then empties the old one; if the second write is refused the first is taken back, and if that also fails the editor says in words which place holds the reference now.

A change that the setting no longer allows (the text changed since the line was drawn, or the server refuses the value) writes nothing and gives the reason.

## Undo and redo

Every change made in the Mapping tab can be undone: **Ctrl+Z** undoes, **Ctrl+Shift+Z** or **Ctrl+Y** does it again, and the two buttons beside the tabs do the same. After a change a message with an **Undo** button appears. The history holds the last 50 changes of this editor, is not kept when you leave the editor, and covers **only** changes made in the Mapping tab: deleting or moving a node and every change in Definition are not undone by it. If the setting was changed in the meantime, the undo writes nothing and says so.

## When a mapping is wrong

- A **square red badge** with a number on a node means that a reference in it names a node that cannot be found (deleted, or in another graph). There is no line to draw; press the badge to list the references with the reason, and remove them or map the value again.
- A **red dash-and-dot line ending in a cross** means that the node exists but the value is not there any more: the node leaves no result, has no such file, is no list, or the answer format of an agent no longer has that field.
- A **!** on the label of a line is a warning that the type of the value does not fit the field of an Output node. It never blocks anything.
- Values that depend on the run (the data of a Code or HTTP node) are not judged.
- The editor asks the server to judge the references a moment after each change, and the server's answer wins where it has one: a name that no node of any action has is marked too, while a name that belongs to another action is not, because that is a question of the order the nodes run in. Without an answer the tab judges by itself.

None of these looks only depends on colour: the shapes and the words in the details say the same.

## Typical mistakes

| Mistake | What happens | Cure |
|---------|--------------|------|
| You drop on a node that has no place for a reference | The editor says why and writes nothing | Choose another node, or map in the node window. |
| A reference in a Code node's **Input files** is removed | The server refuses a line without a file, the reason is shown | Delete the line in the node window. |
| You expect Undo to bring back a deleted node | Nothing happens: it covers mappings only | Copy a node before you delete it. |

## Related pages

- [The editor screen](graph-editor-screen.md)
- [Keyboard and mouse](graph-editor-keys.md)
- [Variables and references](variables-and-references.md)
- [Saving, drafts and the check](graph-editor-saving.md)
