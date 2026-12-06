---
id: graph-editor-saving
title: Saving, drafts and the check
summary: When the graph editor saves (at once, no Save button), how the draft and the published version relate in the toolbar, what happens when a save is refused or the draft changes elsewhere, and the check before publishing with its messages.
order: 650
since: 0.1.0
tags: [graph editor, save, draft, publish, discard draft, check, messages, invalid graph, errors, warnings]
---

# Saving, drafts and the check

## Everything is saved at once

The graph editor has **no Save button and no unsaved state of the drawing**. Each change goes to the server the moment you make it:

- adding, deleting, renaming and moving a node (the position when you let go), resizing a stage;
- drawing, replacing, restyling and deleting a connection;
- a setting in the settings window: a one-line field when you leave it or press **Enter**, a multi-line field when you leave it or press **Ctrl+Enter**, a choice, switch or checkbox when it changes. Closing the window, or selecting another node, saves a field with text that you typed and did not leave yet;
- the name of the pipeline or of the action definition, in the title.

The exception is the **node window** of the nodes **If** and **Edit Fields**: it saves when you press **Done** and drops everything on **Cancel**.

What you edit is the **draft**. How a draft becomes a version, and which of the two runs, is explained in the chapter on pipelines. The mark in the toolbar shows where you stand: **Draft**, or **v3 published** while the draft equals published version 3.

## Publish and discard

When the draft differs from the published version, the mark is a button. It opens a small window:

- **Publish** makes the draft a new version. Before that the editor asks the server for the check (below). A pipeline or an action definition that has never been published can be published; one whose draft equals the published version offers nothing.
- **Discard draft** asks `Discard the draft? The changes since version 3 are lost; the draft becomes version 3 again.` and then sets the draft back to the published version. It is offered only when a version is published.

## When a save is refused

If the server refuses a change, the editor shows the reason in the bar at the top of the canvas and draws the drawing again as the server holds it, so that what you see is what is stored. A refusal that has no reason of its own reads "That change is not allowed."; a failure of the connection reads "The change could not be saved." The reasons for a refused connection are in [Connections and ports](graph-editor-connections.md). A refusal inside a settings field is shown at the field and the text you typed stays in it. In the node window it is shown in the window and the window stays open.

An editor that cannot load its drawing says "The editor could not be loaded." (or "This pipeline or action does not exist." for an address with no drawing), with a button to retry.

## When the draft changes elsewhere

The draft can also be changed by someone or something else: the assistant, another tab, a second person. The open editor notices it. If nothing is being edited it loads the new draft at once and says "The draft was changed by" and the name of the actor. While a window is open or a line is being drawn it shows the same message with a button **Refresh** instead, so that your work is not pulled away.

## The check

The **check** reads the draft and runs nothing. The editor asks for it when you press **Publish**; the draft is never checked while you edit. Each result is an **error** (something that cannot work: a reference to a node that is not there, a secret that does not exist, a loop without a branch) or a **warning** (something that may work). Errors come first, and each result names the node.

The check looks at the settings, not at the shape of the drawing. A node that no line reaches, or an Output that nothing feeds, is not a result. What it does look at includes:

| Result | Level | Message |
|--------|-------|---------|
| A reference to a node that does not exist | error | `${(Missing).output}: no node is named 'Missing'` |
| Two nodes with the same name in a reference | error | `${(Note).output}: 2 nodes are called 'Note'; refer to the one you mean by its id (pick it in the list)` |
| A For Each or Repeat with nothing on its branch output | error | `'Each' has nothing connected to its output 'each': there is no branch to run for each item` |
| A loop with nothing leading back | warning | `nothing leads back to the input 'next' of 'Each', so the branch runs only for the first item` |
| A required field left empty | error | `the list to go through is not set: fill the field 'list'` |

The messages about references are explained in [Variables and references](variables-and-references.md); the other node kinds add their own.

With no result the draft is published. With results the editor opens a question: "The check found 3 error(s) and 1 warning(s) in the draft. An error cannot work and fails a run where it is; a warning may not work. Publish anyway, or cancel and keep editing?" The list is shown with the node names, and the button **Publish anyway** publishes over the results (red when there are errors). A secret in plain text is different. The editor already refuses to store a text that looks like a known token (a setting field shows "'URL' looks like a GitHub token written in plain text: keep it in the credential store (Settings, Credentials) and refer to it with ${secret:NAME} or a credential field"). If a draft holds one nevertheless, the check blocks the publication: the window says **A secret is written in plain text** and "1 secret(s) are written in plain text in the draft, so it cannot be published. Keep them in the credential store (Settings, Credentials) and refer to them with ${secret:NAME} or the credential field of the node, then publish again." It lists what to change and cannot be confirmed.

The application programming interface refuses to publish over results as well, with the status 409, unless the caller confirms them.

## What makes a drawing invalid

- **While drawing:** a connection that breaks a rule is refused at once (the table in [Connections and ports](graph-editor-connections.md)). A node that the editor does not offer cannot be added: "A pipeline cannot contain a script", "A action cannot contain a stage", "A SQLite can only be used in a guard action". The Trigger, the Output and the Complete node cannot be added twice or deleted.
- **When publishing:** the errors of the check. They do not stop you, except a secret in plain text.

## Limits

A name has 1 to 255 characters. A position or a size is at most 1,000,000 units from the origin. A stage is never smaller than its actions need. The zoom is between 25% and 200%. The editor and the node interface set no limit on the number of nodes or connections of a drawing.
