---
id: executions-detail
title: The page of one execution
summary: How to open the flow of one execution, what its header, canvas and panel show, how the error of a node appears at the node with the link Show error, and where outputs, files and the comments a run made are.
order: 1730
since: 0.1.0
tags: [execution, flow, detail, error, show error, output, files, path, passes, context]
---

# The page of one execution

The page of one execution is **the flow**: the pipeline as it was frozen when the run started, drawn read-only, with what happened at every node. It answers three questions: where did the run go, where did it stop, and why. The same steps are also listed in the tab **History** of the card, one execution at a time; the flow adds the picture.

## Open it

- On the page **Executions**, click the number of the execution (`#N` in the column **Execution**).
- In the tab **History** of a card, open an execution and press **Open flow**.
- The address is `/artifacts/NUMBER/executions/ID`.

The button at the top left says where you came from: **Back to executions**, **Back to the board**, **Back to the card**, or **Back to the pipeline NAME** / **Back to the action NAME** when you came from an editor. An execution that was deleted, or a link that is not right, shows `This execution does not exist` with `It was deleted, or the link is not right.`

## The header

The header names the execution (`Execution #N of #M title`), shows its state as a chip, the flag **Dry run** when it is one, and these facts: **Pipeline**, **Started**, **Duration** (counted up while it runs), **Started by** and **Started at** (the stage and action it began with, for example `Stage 1 › Greet`). If guards acted in the run, a list **What the guards did** follows.

When the run ended `failed` or `stopped`, a bar under the header says so. A short reason is shown whole (`The run failed: Field 'msg': ${var.who}: variable 'who' is not set`, or `The run was stopped: stopped`). Since 0.6.0, a reason longer than 100 characters is not cut: the bar says `The run failed.` and the link **Show error** opens a window **Why the run failed** (or **Why the run was stopped**) with the whole text.

## The canvas

The canvas draws the frozen pipeline with the editor's own picture. Every node carries its mark (**Passed**, **Failed**, **Running**, **Stopped here**, **Skipped**, **Not run**; see [The states of an execution](executions-states.md)). A line says `gone along once` or `gone along 3 times`. A node that ran an action or a called pipeline can be opened (**Enter** or the button **Open ...**): the flow then shows the inside, and **Back** and the crumbs lead out again. **Zoom in**, **Zoom out** and **Fit** work as in the editor.

A node that ran several times (a loop, a retry through On Error) shows `3 passes`. A node of a For Each says `Item 2 of 5`, of a Repeat `Round 2 of 10` ([Lists and loops](lists-and-loops.md)). The panel has **Previous pass** and **Next pass** for such a node (`Pass 2 of 3`).

## The error at the node

Why a node failed is shown **at the node**, not only at the top. Under a failed node the picture says `This step failed.` (or `This step was stopped.`) and the reason of its step:

- A reason of up to 100 characters is shown whole under the node.
- Since 0.6.0, a longer one is a short line with the link **Show error**. It opens a window titled `Error of NAME` (or `Why NAME was stopped`) with the whole text. Closing it returns the focus to the node.

For a node that ran an action or a pipeline, the error of what failed inside is shown at that node too, so the failure is visible from the top without entering. Only where no step says why (an action whose input did not fit, a stopped run) is the note of the execution the reason of the node where the run ended.

## The panel

The panel beside the canvas has three registers. The chosen register is in the address (`#overview`, `#trace`, `#context`).

| Register | What it holds |
|----------|---------------|
| **Overview** | The **Path**: every node of the visit in the order it ran, with its mark, its exit code and its time; a click selects it. Under **Details**: the facts of the selected node, its **Reason**, its **Output**, **Data** and the files it made. |
| **Trace** | The rounds of an agent node: shown only when the selected node is an Agent node. See [The rounds of an agent in the trace](execution-trace-rounds.md). |
| **Context** | The **Run context**: the variables and the latest result of each node, as the run holds them. |

If nothing is selected the panel says `Select a node of the path or of the canvas to see what happened there.` A node that ran no steps says `It ran no steps.`; an action without a definition says `This action has no definition, so nothing ran.`

### Output, data and files

The output of a step is loaded when you open **Output** (it says `Loading...` first). It is complete up to the limit the step keeps; a cut output says so (`The output was cut off: only the beginning is kept.`). If it cannot be loaded, the panel says `The output could not be loaded. Close and open it to try again.` The **Data** block holds the step's data as JSON, and `Files made` lists the files a node left for later nodes with their path, size and the start of the checksum, never their text ([Passing files between nodes](passing-data-files.md)). Files exist only while the execution runs; after it ends the step still lists them.

The facts of a step also say how many tries a node took (`Tried 2 times`, with the reason of each failed try) when **Retry on fail** was on ([When a node or an action fails](actions-failures.md)).

### Comments the run made

The flow does not show comments. A comment that an Artifact node wrote is on the card, in its tab **Comments**, marked **Run**, with the name of the node as its author ([The Artifact node and the comments of a card](node-artifact.md)). The step of that node says that it wrote one.

## Live

While the execution runs the page follows it: nodes change their marks, the duration counts, and the panel fills in. See [Live updates and monitoring](executions-monitoring.md).

## Related pages

- [Reading the steps of an execution](execution-trace-steps.md): every field of a step.
- [Following a failure](execution-trace-find.md): a walk through a failed run.
- [What the execution shows of an agent](agents-run.md).
