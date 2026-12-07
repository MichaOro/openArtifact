---
id: pipelines
title: Pipelines and the pipeline editor
summary: What a pipeline is and how it relates to stages, actions, runs and executions, which pages of this chapter explain the list, the editor, the nodes, the order, publishing, starting and the dry run, and where to look first.
order: 500
since: 0.1.0
tags: [pipeline, stage, action, editor, publish, draft, start, dry run, chapter]
---

# Pipelines and the pipeline editor

A **pipeline** is the path a card takes. It is drawn once, on a canvas, and started on any card. [Getting started](getting-started.md) builds a first one; this chapter explains the rest.

## The words of this chapter

| Word | What it is |
|------|-----------|
| Pipeline | A graph of five kinds of node: **Trigger**, **Stage**, **Action**, **Pipeline** and **Complete**. It says in which order work happens, not what the work is. |
| Stage | A step of the pipeline and a frame that holds actions. Stages run one after the other. |
| Action | A place in a stage that runs an **action definition**. Actions of a stage run along their connections, **On Pass** and **On Error**. |
| Action definition | The work itself: a small graph of execution nodes between a Trigger and an Output. One definition can be run by many actions. It has its own chapter. |
| Pipeline node | A node that runs another pipeline in its place and takes its outputs. |
| Draft | What you edit. It is saved at every change. |
| Version | A numbered, frozen copy of the draft that **Publish** makes. Runs use the newest published version, or the draft while nothing is published. |
| Run | Where a card is now in its pipeline and how it is going. One per card. |
| Execution | The record of one start of a card. Every start makes one. |
| Dry run | A run that writes nothing, started from the editor to test. |

A pipeline is the plan, a run is the plan being carried out on one card, and the execution is what remains of it afterwards.

## The pages of this chapter

- [The pipelines page](pipelines-page.md): the list, the panel, creating, renaming and deleting.
- [The pipeline editor](pipelines-editor.md): the screen, the toolbar, saving and links.
- [The nodes of a pipeline](pipelines-nodes.md): Trigger, Stage, Action, Pipeline and Complete with their ports and settings.
- [The way through a pipeline](pipelines-order.md): in what order stages and actions run, and what a failure does.
- [Draft, versions and publishing](pipelines-versions.md): the draft, the check before publishing, going back, what a run keeps.
- [Starting a pipeline](pipelines-starting.md): every way to start, what happens, what refuses a start.
- [Dry run and observe mode](pipelines-dry-run.md): test without writing, and observe a new pipeline on real cards.
- [Pipeline messages and limits](pipelines-mistakes.md): the messages with their cures, the limits.

Not in this chapter: the mechanics of the canvas (moving, connecting, selecting, the keyboard) are in the chapter about the graph editor, the action editor and the definitions in the chapter about actions, single execution nodes in the chapters about nodes, references and variables in [Variables and references](variables-and-references.md), guards in their own chapter, and executions, monitoring and the trace in the chapters about executions.

## I want to ...

| I want to ... | Page and section |
|---------------|------------------|
| Make a new pipeline, rename it or delete it | [The pipelines page](pipelines-page.md), sections "Make a pipeline", "Rename and describe" and "Delete" |
| Find out where a pipeline is used | [The pipelines page](pipelines-page.md), section "The panel of an entry" (tab **Usage**) |
| Know what a Stage, an Action or a Pipeline node does | [The nodes of a pipeline](pipelines-nodes.md) |
| Run a pipeline inside another | [The nodes of a pipeline](pipelines-nodes.md), section "Pipeline" |
| Know which action runs first in a stage | [The way through a pipeline](pipelines-order.md), section "Inside a stage" |
| Go on after an action failed | [The way through a pipeline](pipelines-order.md), section "When an action fails" |
| Publish, or go back to an earlier version | [Draft, versions and publishing](pipelines-versions.md) |
| Understand the list of problems before publishing | [Draft, versions and publishing](pipelines-versions.md), section "The check before publishing" |
| Know what a running execution uses when I publish | [Draft, versions and publishing](pipelines-versions.md), section "What a running execution uses" |
| Start a pipeline on a card, or from a program | [Starting a pipeline](pipelines-starting.md), section "The ways to start" |
| Understand why a start is refused | [Starting a pipeline](pipelines-starting.md), section "Messages that refuse a start" |
| Test a pipeline without side effects | [Dry run and observe mode](pipelines-dry-run.md) |
| Let a new pipeline run on real cards without writing | [Dry run and observe mode](pipelines-dry-run.md), section "Observe mode" |
| Look up a message | [Pipeline messages and limits](pipelines-mistakes.md) |
