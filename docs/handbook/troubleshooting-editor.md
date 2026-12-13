---
id: troubleshooting-editor
title: The editor will not connect, publish or keep a change
summary: What to do when the graph editor refuses a connection or a node, a port is missing, publishing is refused or does nothing, a change seems lost, or the editor does not load, with the causes in order.
order: 2460
since: 0.1.0
tags: [troubleshooting, editor, connection, port, publish, draft, save, check]
---

# The editor will not connect, publish or keep a change

The graph editor draws pipelines and action definitions. It has **no Save button**: every change goes to the server at once, and what you see is what is stored ([Saving, drafts and the check](graph-editor-saving.md)). So a problem in the editor is either a change the server refused, or a mix-up between the **draft** you edit and the **published version** that runs.

## A connection is refused

The editor lights only the ports that can take the line you are drawing. When you let go on a port that is not lit, nothing happens. If a connection reaches the server and breaks a rule, the bar at the top of the canvas shows the message and the drawing is read again.

| What you see | Cause | Cure |
|--------------|-------|------|
| The port you want does not light | A connection always goes from an output to an input, and each pair of nodes has rules: stages connect to stages, actions to actions of their own stage or to the stage end. | Draw from the other end, or check the table of ports ([Connections and ports](graph-editor-connections.md)). |
| `Stages connect to stages; actions are reached from inside a stage` | A node of the main line was connected to an action. | Connect it to a stage. |
| `A stage cannot be connected to itself` | The two ends are the same stage. | Connect it to another stage. |
| `A tool attaches to the Tools port of an Agent node` / `Only a tool node attaches to Tools` | A tool was connected to something other than **Tools**, or a node that is no tool to **Tools**. | Connect a tool only to the **Tools** port of an Agent node. |
| The port **On Fail** or **On Error** is not there | It exists only while **If the node fails** is **Error output**. | Set that choice in the settings of the node. |
| A case of a Switch has no port | A case has an output only when it has a value. | Give the case a value. |
| The second line replaced the first | An output has at most one connection. | Use a node that branches (If, Switch) when the run must go two ways. |

A connection you drew by mistake is removed with the bin on the line or **Delete**; there is no undo.

## A node cannot be added, or is missing

The plus menu offers only the kinds that fit the place: a pipeline cannot hold a script, an action definition cannot hold a stage, and the Trigger, the Output and the Complete node cannot be added twice or deleted. A kind that the operator has switched off is marked **Switched off** in the menu ([Execute Command](node-code.md), "When it is allowed"). A node that no line reaches is not an error: the check does not look at the shape of the drawing, and the node simply never runs.

## Publishing is refused or does nothing

| What you see | Cause | Cure |
|--------------|-------|------|
| The mark in the toolbar is not a button | The draft equals the published version. There is nothing to publish. | Change something. |
| `Nothing changed since version N: there is nothing new to publish` | Only positions or sizes changed. | Nothing to do. |
| A window lists errors and warnings, with **Publish anyway** | The check found something that cannot work (a reference to a node that is not there, a field left empty, a loop with no branch). Errors come first and each names the node. | Correct what is listed, or publish anyway if you know it is fine ([Draft, versions and publishing](pipelines-versions.md)). |
| `A secret is written in plain text` | A key or password is typed into a setting. The window offers no way to publish. | Move it into **Settings, Credentials** and refer to it with `${secret:NAME}`. |
| `Nothing is published yet: there is no version to go back to` | **Discard draft** on something never published. | Publish it, or delete it. |
| The API answers 409 | The check objects, and the call did not confirm. | Publish again with `acknowledge` ([Draft, versions and publishing](pipelines-versions.md)). |

## A change seems lost

Look at the cause that fits:

1. **The node window of If or Edit Fields.** It saves when you press **Done** and drops everything on **Cancel**.
2. **A text field you did not leave.** A one-line field saves when you leave it or press **Enter**; a multi-line field when you leave it or press **Ctrl+Enter**. Closing the window or selecting another node saves a field you typed in.
3. **The server refused the change.** The bar at the top says why, and the drawing is drawn again as stored. A refusal without its own reason reads `That change is not allowed.`; a failure of the connection reads `The change could not be saved.` Try again when the connection is back.
4. **The draft changed elsewhere.** You have the pipeline open in two tabs, or the assistant or the API changed it. The editor says `The draft was changed by` and the name of the one who did it, and loads the new draft, or shows **Refresh** while a window is open.
5. **You pressed Discard draft.** It sets the draft back to the published version, and the changes are gone. It asks first.
6. **You edited the draft, but runs use the published version.** A real run runs the published version; the draft only while nothing is published. Publish, then start again ([Starting a pipeline](pipelines-starting.md)).

## The editor does not load

| What you see | Cause | Cure |
|--------------|-------|------|
| `The editor could not be loaded.` with a retry button | The request failed. | Press the button; if it repeats, reload the page. |
| `This pipeline or action does not exist.` | The address has no drawing: it was deleted, or the address is wrong. | Open it from the list ([The pipelines page](pipelines-page.md)). |

## Related pages

- [Graph editor](graph-editor.md): the chapter.
- [Index of messages](troubleshooting-messages.md).
