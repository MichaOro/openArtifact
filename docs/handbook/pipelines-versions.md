---
id: pipelines-versions
title: Draft, versions and publishing
summary: What the draft of a pipeline is, how publishing makes a numbered version, what the check before publishing says, how to go back, and what a running execution uses when the pipeline changes later.
order: 550
since: 0.1.0
tags: [draft, version, publish, discard, rollback, republish, check, freeze, snapshot, secret]
---

# Draft, versions and publishing

A pipeline exists in two forms. The **draft** is what you edit. A **version** is a frozen copy of the draft, with a number. This page explains how they relate, what you do to make a version, and which of them a run reads.

## The draft

Everything you do in the editor changes the draft, and the editor saves each change when you make it. There is no **Save** for the graph and no "unsaved" state. A pipeline that nobody published runs its draft: that is why the first pipeline of [Getting started](getting-started.md) needs no publishing.

The draft may be wrong. A wrong draft harms nothing as long as a published version exists: runs use that version. And when nothing is published, a start runs the draft as it is, wrong parts included.

## What a version is

**Publish** copies the draft into a new version, numbered 1, 2, 3 ... A published version is never changed again; only a newer one replaces it as the version that runs. Published versions stay in the list for ever (until the pipeline is deleted).

What belongs to a version, and so decides whether the draft differs from it: the nodes (kind, stage, name, the action definition or pipeline they run, their settings), the connections and the observe mode. What does not: the position and the size of a node, the style of a line. Moving a node does not make `Draft has changes`.

The mark in the toolbar of the editor says where you are: `Draft` (nothing is published, or the draft differs from the published version) or `v3 published` (they are equal). Hover it for the sentence behind it: "Nothing is published: executions run the draft.", "The draft equals the published version 3." or "The draft differs from the published version 3: executions use version 3 until the draft is published." In the list of pipelines the same state reads `Draft`, `Draft has changes` or `v3 published`.

## Publish

The mark in the toolbar is a button while there is something to do. It opens a small window with **Publish** and, when a published version exists that the draft differs from, **Discard draft**. The tab **Versions** of the pipelines page has a **Publish** button too; it does the same.

1. Press **Publish**. The application first runs the check (next section).
2. With nothing to report, a window asks: "Publish the draft as a new version? Executions that start from now on use it." Confirm.
3. The mark reads `v4 published`. Starts from now on use version 4. Runs that started before it keep the version they started with.

When the draft equals the published version there is nothing to publish: the mark is only a label, and a call to the API is refused with `Nothing changed since version 4: there is nothing new to publish`.

## The check before publishing

The check reads the draft and runs nothing. It looks at every `${...}` reference in the settings of the nodes of the pipeline (for example the **Inputs** of its actions) and at the inputs its actions need. It reports **errors** (it cannot work) and **warnings** (it may not work):

| Level | Message (the part in quotes is fixed) | Meaning and cure |
|-------|----------------------------------------|------------------|
| Error | `${card.zzz}: the artifact has no field 'zzz'` | The card has no such field. Define the field on the board or correct the name. |
| Error | `${(Nope).output}: no node is named 'Nope'` | The reference names a node that is not there. Pick the node again from the reference list. |
| Error | `'NAME' needs the input 'who' (required) and it has no value here; give it one on this node` | An action or Pipeline node runs a definition with a required input and its **Inputs** have no value for it. |
| Warning | `'NAME' gives a value to 'x', which the action does not declare` | A value is mapped for an input the definition does not have. Remove it. |

The check of a pipeline reads the nodes of the pipeline only. The nodes inside an action definition are checked when that definition is published, with messages of their own. [Variables and references](variables-and-references.md) explains the references.

If the check finds something, a window opens instead of the plain question. Its text: "The check found 2 error(s) and 0 warning(s) in the draft. An error cannot work and fails a run where it is; a warning may not work. Publish anyway, or cancel and keep editing?" It lists every item with its level (**Error** or **Warning**) and the node. **Publish anyway** publishes with the problems; cancelling keeps you in the editor. The reason for allowing it is that a draft may be half done, and a wrong version only fails where the error is.

**A secret in plain text is never published.** When a node that takes texts for a call (an HTTP node, for example, so in an action definition) holds a stored credential's value as plain text, a password or a token typed into a setting, the window says "A secret is written in plain text" and offers no way to publish: "N secret(s) are written in plain text in the draft, so it cannot be published. Keep them in the credential store (Settings, Credentials) and refer to them with ${secret:NAME} or the credential field of the node, then publish again." The cure is to move the value into the credential store.

Through the API, a publish that the check objects to is refused with 409: `The check found N thing(s) to look at before publishing; publish again with acknowledge to publish anyway`. The same call with `"acknowledge": true` publishes. A secret in plain text is refused with 409 even then.

## Discard the draft

**Discard draft** throws the changes since the published version away: the draft becomes that version again, nodes, connections and settings. The window asks "Discard the draft? The changes since version 3 are lost; the draft becomes version 3 again." What runs does not change. It is refused with `Nothing is published yet: there is no version to go back to` when nothing is published and with `The draft equals version 3: there is nothing to discard` when there is nothing to discard.

## The Versions tab: look and go back

In the pipelines page, tab **Versions**, each version is a row with its number, the date, who published it (`Published by User`, or `Published by API`) and the chip **In use** on the one that runs. A version made by going back reads `Rollback to version 2, published by User`.

- **Show** draws that version in the tab **Graph**, read-only ("Showing version 2, read-only."). **Back to the draft** leaves it.
- **Publish again** (on a version that is not the one in use) asks "Publish version 2 again? This makes a new version with its content; the history stays as it is, the draft is not changed." and makes a new version with the old content. Going back never deletes anything and never touches the draft. Publishing the one in use again is refused: `Version 4 is the published one already`.

## What a running execution uses

A start **freezes** what it needs: the pipeline, every pipeline it calls, every action definition its actions run, and the agents and guards they use. The frozen copy is the one the execution walks. So:

- Publishing, discarding or editing later does not change an execution that is running.
- A start that waits in the queue freezes only when it begins to run, not when you pressed the button (see [Starting a pipeline](pipelines-starting.md)).
- The execution records the version of the pipeline it read: its number, or `0` for the draft.
- A **rerun** of a finished execution never reuses the frozen copy; it starts a new execution with the version that is published now (when there is none, the rerun is refused with `"NAME" has never been published: a rerun runs the published version, so publish it first`).

An action definition has its own versions. A pipeline names its definitions, not their versions: after you publish version 5 of an action definition, the next start of the pipeline runs version 5 of it, even though the pipeline's own published version is older. A definition that was never published runs its draft. Publish the definitions you changed, then the pipeline.

## Typical mistakes

| What you see | Cause and cure |
|--------------|----------------|
| You edited, but runs still do the old thing | The pipeline has a published version and your edit is in the draft. Publish. |
| You published, but the card did what it did before | The run you look at started before. Start again. |
| `Nothing changed since version N: ...` | Only a position or a size changed. There is nothing to publish. |
| The publish window opens with errors | Read each item; correct it, or publish anyway when you know the draft is half done. |
| "A secret is written in plain text" | Move the secret into **Settings, Credentials** and refer to it. |

## Limits

Published versions are kept until the pipeline is deleted.

## Related pages

- [Starting a pipeline](pipelines-starting.md): what a start freezes and what it refuses.
- [Dry run and observe mode](pipelines-dry-run.md): testing the draft before it is published.
