---
id: actions-versions
title: Draft and published versions of an action definition
summary: How an action definition has a draft that you edit and published versions that runs use, how Publish, Discard draft and Publish again work, what the check before publishing reports, and what a run that is already going uses.
order: 750
since: 0.1.0
tags: [publish, draft, version, discard draft, publish again, rollback, check before publishing]
---

# Draft and published versions of an action definition

You edit the **draft** of a definition. A **published version** is a frozen copy of the draft. Runs use a published version, so that you can change the draft without changing what runs until you decide to.

## What a run uses

| State of the definition | What a new run uses |
|-------------------------|---------------------|
| Never published | The draft. A definition that was never published runs as you edit it. |
| Published | The published version that is marked **In use**, even when the draft has changes. |

The editor says it with the mark in the toolbar. **Draft**: nothing is published, runs use the draft. `v3 published`: the draft equals version 3. **Draft has changes**: the draft differs from the published version, and runs use the version until you publish again.

A run **freezes** what it uses when it starts: the pipeline and all definitions in it, each in the version that was in use at that moment. Publishing while a run is going does not change that run; it changes the runs that start afterwards.

Publishing a definition reaches every pipeline that uses it, with no need to publish the pipeline: the pipeline refers to the definition, and each start reads the version in use at that moment. That is the point of a definition and also its risk, see [The list of actions](actions-list.md), tab **Usage**, to know where it reaches.

## Publish

Press the mark in the toolbar and choose **Publish**, or press **Publish** in the tab **Versions** of the list. The window asks `Publish the draft as a new version? Executions that start from now on use it.` The version is numbered one higher than the last one. Publishing is refused when nothing changed:

`Nothing changed since version 2: there is nothing new to publish`

Moving a node does not count as a change; its name, settings, connections and the Output and Trigger settings do.

### The check before publishing

Before it publishes, the application checks the draft without running it. The check reports **Error** items (something that cannot work and fails a run where it is, for example `${input.who}: this action declares no input 'who' (its inputs: none); declare it on the Trigger`) and **Warning** items (something that may not work). If there are any, the window lists them and offers **Publish anyway**; you can also cancel and keep editing. You may publish over errors and warnings; the application leaves that decision to you.

One kind of item blocks for good. A secret written in plain text in a setting (a key, a password) is never published, whatever you confirm: **Publish anyway** does not help. The editor already refuses such a text when you save the setting (`'Headers' looks like a GitHub token written in plain text: keep it in the credential store (Settings, Credentials) and refer to it with ${secret:NAME} or a credential field`); the check is the second barrier for a draft that got one in some other way. Keep secrets in **Settings > Credentials** and refer to them as `${secret:NAME}`.

The check also looks at the pipelines that use the definition. When the new version no longer declares an input that a stage gives a value to, or has a new required input that a stage gives no value to, or drops outputs a pipeline may read, it adds a warning that names the stage, for example `Flow: Action has no value for the new required input 'who'`.

## Discard the draft

If you do not want the changes since the last publication, open the mark in the toolbar and choose **Discard draft**. It asks `Discard the draft? The changes since version 3 are lost; the draft becomes version 3 again.` What runs does not change. It is refused when nothing is published (`Nothing is published yet: there is no version to go back to`) and when the draft equals the version (`The draft equals version 3: there is nothing to discard`).

## Publish again

The tab **Versions** lists the versions, newest first. Each has **Show** (the tab **Graph** shows that version read-only, with a note **Showing version 2, read-only.** and a button **Back to the draft**) and, unless it is the one in use, **Publish again**. Publish again makes an old version the new one: it is added as a **new** version with the old content, the history stays, and the draft is not touched. It is the way back after a bad change. Publishing a version that is already in use is refused (`Version 4 is the published one already`); a number that does not exist gives `Version 9 does not exist`.

The tab **Changes** of the list records every change of the definition (for example created, renamed, published, discarded, republished) with who made it.

## Example: the draft changes, the run does not

A definition has one node that sets `msg = Hi ${input.who}`. You publish it as version 1 and then change the line to `msg = Hello ${input.who}`. A card started now gets `Hi`, from version 1. After **Publish** (version 2) the next card gets `Hello`.

Related pages: [Inputs and outputs](actions-inputs-outputs.md), [Actions and action definitions](actions.md).
