---
id: pipelines-dry-run
title: Dry run and observe mode
summary: Test a pipeline from the editor without changing anything outside it - what a dry run does and skips, how it differs from a real run - and the observe mode that makes every run of a pipeline a dry run.
order: 570
since: 0.1.0
tags: [dry run, test run, test card, mock, observe, observed, version, draft, skipped writes]
---

# Dry run and observe mode

A **dry run** runs a pipeline under real conditions but does not change anything outside the run. It is the test run of the editor: you see the steps, the outputs and the reasons of failures, and nothing is sent, written or created. The **observe mode** turns this into a state of a pipeline: while it is on, every run of the pipeline is a dry run.

## What a dry run does and what it skips

A dry run walks the pipeline exactly like a real run: the same order, the same references, the same checks. A node that only **reads** runs for real; a node that **writes** is not run. It is *skipped*: its step passes and says what it would have done. For an HTTP node with the method POST the step carries:

```text example=notify
Trigger.out -> Send.in
Send.pass -> Output.pass
```

```text setting=notify.Send.method
POST
```

```text setting=notify.Send.url
https://example.com/hook
```

```text setting=notify.Send.body
card ${card.title}
```

Run as a dry run on the card `Release`, the step `Send` has the data:

```json expected-data=notify step=Send
{"dry_run": true, "would_have": "sent POST https://example.com/hook with a body of 12 characters"}
```

Which nodes write is declared per node and sometimes per setting. An HTTP node writes unless its method is GET, HEAD or OPTIONS. The Artifact, GitHub and Workbench nodes write with their writing operations (reading ones such as *Get comments* or *List* run). A *Delete* of an Artifact node without **Allow deleting** fails in a dry run as it would in a real run; with it on, the step is skipped and says which card it would have deleted ([The Artifact node: Operator and Resource](node-artifact-operations.md)). A Postgres node writes only with **Allow changes** switched on. An Execute Command node writes unless **Read only** is on. Edit Fields, If, Switch, Timer and the Code node (Python) run in a dry run: an If or a Switch decides for real, in a stage and between the stages, so a dry run takes the way a real run would take with the same values, and the stages of the other ways are `skipped` in its stage list. A Timer does not wait in a dry run, in an action, in a stage or between the stages: its step says `Dry run: would have waited 5 s`. What a node does not declare counts as writing. A node that the dry run skipped leaves no result, so a later node that reads its output fails with a message that names the skipped node and says to use mock data.

The values the node *would have been given* are worked out first: a reference that cannot be resolved, or an address that is not allowed, fails the step as the real run would. A dry run does not hide a mistake behind the skip.

## Mock data

A **mock** is the result a node hands over in a dry run instead of running. It is set in the window of the node in the action editor, in the register **Mock** next to **Settings**: **Mock active**, the **Outcome** (**Passed** or **Failed**), the **Output**, **Data (JSON)**, a **Reason** and the **Files** the node would have made; **Use the result of the last run** fills it from a real step (of an agent step it brings the prompts as the files `system_prompt.md` and `user_prompt.md`; the other files of a run are gone when it ended, so you type or paste them). A later node reads a file of a mock as `${node:ID.file:PATH}` (a mocked agent with a long answer also has `output.md`), so the flow and the mapping behind a mock can be tested. The data of an agent step is taken over unchanged, so a mock can replay a run in which the fallback model answered (`fallback` and `fallback_used`, see [Models and how one is chosen](llm-providers-models.md)). A long text of a result (an agent's answer that went to a file, `answer_body.md`) is gone with the run it came from: add it under **Files** yourself, or the step of the mock says that the file is missing. A mock is kept in the draft only: a real run and a published version never use it, and the check before publishing an action definition says so ("N mock(s) are set in this draft; they are not published and a real run never uses them"). No secrets in a mock: it is stored as plain text.

## Start a dry run in the editor

Open the **Trigger** of the pipeline (double-click). Its window has the registers **Inputs** and **Dry run**.

1. In **Dry run**, give a value for every input the Trigger declares (a required one is marked).
2. Choose the **Version**: **Draft** (what you are editing, the default) or **Published**.
3. Optionally press **Add** and choose a **Test card**: search by number or title. Without one, the dry runs belong to a hidden card of the pipeline that no list of the board shows.
4. Read the line under the form: **Checking...**, then "Nothing in the way." or "This would not start:" followed by the reasons. The check is the same as the check before publishing, applied to the pipeline and to every action definition and pipeline it uses; it reports errors only.
5. Press **Start dry run**. While it runs the button is the stop button.

The list below the form shows the dry runs of this pipeline on that card. A click on a row opens the execution in the history. **All dry runs in the history** lists every dry run of the pipeline.

The form can keep your values: **Save as test case** (give it a name first) stores the inputs, **Test case** picks one again and **Delete test case** removes it.

A dry run can also be started from the API (`POST /api/graphs/REF/dry-run` in the editor's interface, with the draft as default; `POST /api/v1/graphs/REF/dry-run` for integrations, with the published version as default) and by the MCP tool `dry_run_graph`.

## How a dry run differs from a real run

| | Real run | Dry run |
|---|----------|---------|
| Version | The published version, the draft while nothing is published | **Draft** or **Published**, as chosen; from the editor the draft |
| Writes | Done | Skipped, the step says "would have" |
| Mocks | Never used | Used for the nodes that have one active (draft only) |
| Card | Remembers pipeline, stage and action; locked while it runs | Keeps its own target; may use a hidden card instead |
| Inputs of the Trigger | None are given | May be given |
| Queue and limits | May be queued at a limit | Never queued, never refused at a limit |
| History | An execution | An execution marked **Dry run**, left out of the counters of real runs |

A dry run is refused while the emergency stop is on ("The emergency stop is on, nothing can be started.") and while the test card is being processed ("This card is being processed right now. Try again when it is done."). Any other refusal reads "The dry run could not be started."

## Observe mode

**Observe** makes every run of a pipeline, from every start, a dry run that reads real data and writes nothing. It is meant for the first days of a new pipeline: you let it run on real cards and look at what it *would* have done, before it does it. The execution is marked **Observed**.

The setting sits at the top of the register **Dry run** of the Trigger window: switch it on and choose **Stop after (days)** and **Stop after (runs)** (days from 1 to 365, runs from 1 to 100,000, or **No limit**). It is part of the draft and goes live **when you publish** ("Applies when you publish."), like everything else in a version. While it is on, the pipeline shows the chip **Observing** in the list and an eye in the corner of the editor.

When a limit is reached, the pipeline is not observed any more but also not released: every start is refused with a message such as `Observation of the pipeline 'NAME' has ended: 3 of 3 runs were observed. Decide: observe it again or release it to run for real.` The chip reads **Starts refused**. Two buttons decide, and both act at once: **Release** lets the pipeline run for real (until a publication changes the mode), **Observe again** starts a new observation from zero. **Stop observing** switches the mode off in the draft; it applies when you publish.

A pipeline that another pipeline calls follows the run that calls it; a called pipeline whose observation has ended fails the call with the same message.

## Typical mistakes

| What you see | Cause and cure |
|--------------|----------------|
| "This would not start:" with a line `NODE: ...` | The check found an error in the draft. Read the line, correct the node. |
| A later node fails and names a skipped node | That node writes and left no result. Give the skipped node a **Mock**. |
| The dry run shows another result than the real run | The dry run used the draft, the real run the published version. Choose **Published**, or publish. |
| Starts are refused with "Observation ... has ended" | The observation reached its limit. **Release** or **Observe again**. |

## Limits

- Observe: 1 to 365 days, 1 to 100,000 runs.
- A mock holds a JSON object; secrets are refused in it. Its output, reason and data together hold up to a whole value and 64 KiB (1024 KiB at the default **Size of a value kept whole**, Settings > Personal > Execution), so it stands in for a real result of any size a run allows. Its files are text, at most 256 KiB together.

## Related pages

- [Draft, versions and publishing](pipelines-versions.md): the check and the versions.
- [Starting a pipeline](pipelines-starting.md): a real start.
