---
id: graph-editor-mapping
title: The Mapping tab
summary: The second view of the editor of an action and of a pipeline - see which node hands a value to which, draw a mapping with a drag or the key M, edit, move and remove it, undo it, what a broken reference looks like, and what is different in a pipeline.
order: 645
since: 0.7.0
tags: [graph editor, mapping, mapping tab, pipeline, picker, reference, undo, redo, anchor, drag, broken reference, inputs of an action]
---

# The Mapping tab

The editor of an **action** and the editor of a **pipeline** have two views, the tabs **Definition** and **Mapping** in the middle of the bar. This page describes the tab for an action; [what is different in a pipeline](#in-a-pipeline) is a section of its own. **Definition** is the editor as the other pages describe it: nodes, connections, the order in which the nodes run. **Mapping** shows the other thing: which node uses a value of which node. Both views have the same nodes at the same places, and the editor always opens on Definition.

A mapping is a [reference](variables-and-references.md) in a setting, for example `${node:Agent.output}` in the body of an HTTP node. The Mapping tab does not keep a second list: it reads the references that are in the settings and draws them, and what you do there writes the setting that holds the reference, nothing else. The text of the setting and the Mapping tab can never disagree.

Mapping says nothing about the **order**. Whether the node you take a value from runs before the node that uses it is a matter of the flow and is checked as before (see [Saving, drafts and the check](graph-editor-saving.md); for a pipeline see [The way through a pipeline](pipelines-order.md)).

## What you see

- A dotted line with an arrow goes **from the node whose value is used to the node that uses it**; a dot marks where it starts. Its label is the last part of the path (`output`, `status`); several references between the same two nodes are one line.
- A line **goes round** the nodes between its two ends, close to the nodes it passes, in a gap between two rows or just outside the row, and round the whole graph only when nothing nearer is free; every line has its own place on the side of a node. Where no way round is left, it runs behind the nodes. A shield in the label means that the line leads into the place of a [guard](guards-inputs.md).
- **Point at a line** with the mouse, with the keyboard or by a tap: the others fade, and the two nodes it joins get a frame.
- Every node shows in its lower right corner how many lines **come to** it (**← 2**) and **leave** it (**3 →**); a node with no line shows none.
- A node that is mapped with no other node is **grey**, like a node that has not run yet. It stays fully usable.
- In this tab the flow connections and the round pins of Definition do nothing: you cannot start, change or delete a connection here.

Press, tap or use Enter on a line to **select** it. Its details open and list each reference of the line: the reference, the node and the setting where it sits, and what is wrong with it, if anything.

**Select a node** (a click, a tap, or **Space**) to see its lines: they stay full, the others fade (in a graph of more than eight lines down to their two ends), and the nodes at their other ends get a frame. Its details list **Gets values from** and **Gives values to**, a row for each line with the other node, the value and where it sits; point at a row to see its line, press it to select the line. **Escape** or a click on the empty canvas lets go.

## Making a mapping

A node that leaves a value has a violet **anchor**. There are three ways to start:

1. Drag the anchor onto the node that should use the value.
2. Focus a node and press **M**.
3. Open the menu of a node (the **...** button or the right mouse button) and choose **Map a value from here...**.

A **picker** opens. On the left is the tree of the values of the first node, on the right the places of the second node that take a reference. Choose a value and a place; the result line shows what will be written. **Nothing is written before you press Map**, and Cancel, Escape or a change of the graph from outside close the picker without writing.

The reference is **added at the end** of the place, never written over what is there; a place that is empty gets it as its whole value, and a place that has a maximum length refuses a reference that would not fit and says so. The places are the text settings of a node, the rows of an agent's inputs and of Edit Fields, the sides of an If or Switch condition, the values of the list changes of an Artifact node, the input files of a Code node (a file only), the values of an Output node and, in a pipeline, the inputs of an action or pipeline node and the values of the Complete. In an Output node you can also choose **+ New output field**: the field gets a name made from the node and the value (`agent_output`, with `_2` if it exists), which you may change before you press Map. A pipeline that places the action sees the new field after the action is published again. Edit Fields in the JSON mode is not a target.

## Remove, edit and move

In the details of a line each reference has two buttons:

- **Remove** cuts that one reference out of its setting (and one space beside it). The rest of the text stays.
- **Edit** opens the picker with the value and the place already chosen. Change the value and the reference is replaced where it stands; change the place and it is **moved**, also to another node; or both. Before and after are shown, and nothing is written before you press **Change**. A move writes the new place first and then empties the old one; if the second write is refused the first is taken back, and if that also fails the editor says in words which place holds the reference now.

A change that the setting no longer allows (the text changed since the line was drawn, or the server refuses the value) writes nothing and gives the reason.

## Undo and redo

Every change made in the Mapping tab can be undone: **Ctrl+Z** undoes, **Ctrl+Shift+Z** or **Ctrl+Y** does it again, and the two buttons beside the tabs do the same. After a change a message with an **Undo** button appears. The history holds the last 50 changes, is not kept when you leave the editor, and covers **only** changes made in the Mapping tab, not deleting or moving a node or anything in Definition. If the setting was changed in the meantime, the undo writes nothing and says so.

## When a mapping is wrong

- A **square red badge** with a number on a node means that a reference in it names a node that cannot be found (deleted, or in another graph). There is no line to draw; press the badge to list the references with the reason, and remove them or map the value again.
- A **red dash-and-dot line ending in a cross** means that the node exists but the value is not there any more: the node leaves no result, has no such file, is no list, or the answer format of an agent no longer has that field.
- A **!** on the label of a line is a warning that the type of the value does not fit the field of an Output node. It never blocks anything.
- Values that depend on the run (the data of a Code or HTTP node) are not judged.
- The editor asks the server to judge the references a moment after each change, and the server's answer wins where it has one: a name that no node of any action has is marked too, while a name that belongs to another action is not, because that is a question of the order the nodes run in. Without an answer the tab judges by itself.

None of these looks only depends on colour: the shapes and the words in the details say the same.

## In a pipeline

The tab is the same: the editor opens on Definition, the connections and pins do nothing in Mapping, and Undo and Redo cover what you change there. What differs is which nodes read a value and which leave one.

- **A stage is a frame, not a node.** It takes no reference and has no line of its own. A line from the action of one stage to an action of the next runs across the frames.
- **What reads a value.** The **Inputs** of an Action node and of a Pipeline node (one value for each input the definition or the called pipeline declares on its Trigger), the values of the **Outputs** of the **Complete**, and the conditions of an **If** and the rules of a **Switch** in a stage or between the stages. A **Timer** takes no reference: a drop on it writes nothing and says so.
- **What leaves a value.** An Action or Pipeline node whose definition declares outputs, an If, a Switch and a Timer. An action's own nodes are not nodes of the pipeline and make no line.
- **The name of a node.** A placed action or Pipeline node is shown by the name of its definition (or of the called pipeline), not by a name of its own. When the same definition is placed more than once, the nodes are told apart by a number after the name (a space, a hash sign and the number).

### Making a mapping in a pipeline

Drag the anchor of an action onto an Action node. The picker lists one place for each input that the definition **declares**, named after the input, and **Map** writes the setting **Inputs** of that node as a whole; an input left empty is dropped. Edit and move work between inputs, between nodes and into the values of the Complete, and **+ New output field** works at the Complete as it does at an Output node. The inputs are those of the version that **runs**: a new input appears as a place after its action is published, and a picker that is open at that moment closes without writing. A node whose definition declares no inputs says so and offers no place.

An action or pipeline that declares **no outputs** has no anchor. When you start from it, the editor says "declares no outputs, so it leaves no value to map" and where to declare them: the **Output** node of an action, the **Complete** node of a pipeline. The button **Open the action** (**Open the pipeline**) goes there, with the way back.

### What a line says in a pipeline

Two more words are added to the red dash-and-dot line of [When a mapping is wrong](#when-a-mapping-is-wrong):

- "declares no output NAME. Its outputs: ..." (or "declares no outputs"): the reference reads a value the definition does not declare. The editor knows it from the outputs it has read; a node it has not read yet is not judged.
- "declares no inputs and no outputs, so it leaves no result to read": the server's word for a definition that declares neither.

The tab judges **data only**, as in an action. It does not mark a reference to a node that runs later, to a node of a way that was not taken, or to the result of an earlier stage when the run starts at a later one (nothing of the earlier stages ran). It gives no hint about `${input.NAME}` either: in a pipeline that has a value only in a dry run that was given inputs and when a Pipeline node calls the pipeline (see [Variables and references](variables-and-references.md)). The order is a matter of the check before publishing, which has its limits (see [The way through a pipeline](pipelines-order.md)).

The tab always shows and edits the **draft**; **Show** in the tab **Versions** of the pipelines page draws an older version without the tabs.

## The inputs of a guard's action

Where a guard is attached, its action's inputs are filled in rows like the inputs of an action node: in the attach dialog and in the window **Guard inputs – NAME** ([The inputs of a guard's action](guards-inputs.md)). The explorer joins these windows like a node window, and their tree button opens it: at the watched node for a guard on a node, with no node chosen for the other places. On a place that is not a node, the action's inputs and its loop are not values the guard can read: the suggestions leave them out, and a click on such an entry in the explorer copies it and says "Copied ${input.topic}: a guard here cannot read the inputs or the loop of an action". A value that reads a node is drawn as a line to the watched card, marked in the details with a shield and the guard's name; its **Edit** opens that window on the input. The picker offers the guard's inputs as places of the watched card.

## Guard values in an action for guards

An action of the type **For guards** ([Guard actions](actions-guard-actions.md)) also reads the values its guard gives it when it fires, as `${var.guard_NAME}` (the list is on [Consequences](guards-consequences.md)). In its editor the **Mapping explorer** lists them as a root of their own, **Guard values**, before the run variables, and the suggestions of a field offer them after `${var.`. The window of the action's **Trigger** says the same under its inputs, and **Show guard values** opens the explorer at them. An action for pipelines lists none of them.

## Typical mistakes

| Mistake | What happens | Cure |
|---------|--------------|------|
| You drop on a node that has no place for a reference | The editor says why and writes nothing | Choose another node, or map in the node window. |
| A reference in a Code node's **Input files** is removed | The server refuses a line without a file, the reason is shown | Delete the line in the node window. |
| You expect Undo to bring back a deleted node | Nothing happens: it covers mappings only | Copy a node before you delete it. |
| In a pipeline you drag from an action that declares no outputs | The editor says where to declare them | Open the action, declare the outputs on its Output node and publish it. |
| In a pipeline a line is not marked and the run still says "has not run yet" | The tab judges data, not the order | Put the node that makes the value in front of the node that reads it. |

## Related pages

- [The editor screen](graph-editor-screen.md)
- [Keyboard and mouse](graph-editor-keys.md)
- [Variables and references](variables-and-references.md)
- [Saving, drafts and the check](graph-editor-saving.md)
- [The pipeline editor](pipelines-editor.md)
- [The way through a pipeline](pipelines-order.md)
