# ADR-105: A yes/no question carries on in the same pipeline: the run ends at the node, the answer starts a new run after it

**Status:** Accepted
**Date:** 2026-11-28
**Supersedes:** —
**Superseded by:** —
**Amends:** [ADR-103](103-questions-to-the-user.md) (a second kind of question and its answer), [ADR-055](055-comments-on-artifacts.md) (comments carry a block and a decision)
**Amended by:** [ADR-111](111-artifact-node-changes-cards.md), [ADR-129](129-execution-queue.md), [ADR-150](150-ask-the-user-carries-on-after-the-answer.md)
**Implemented in:** migration `0075` (`task_comments.resume`, `task_comments.decision`), `engine/resume.py` (the block), `engine/artifact_runner.py` (*Ask yes or no*), `engine/runner.py` (`_ask_yes_or_no`, `_RunWaitingError`, `start(resume=…)`, the start after the node in `_run_definition`), `comments/answer.py` (the decision), `comments/service.py`, `api/comments.py`, `api/board_tools.py` (`list_open_questions`; `answer_question` was removed with ADR-110), `ui/forms/approval.yaml`, `static/js/tasks/approval-window.js`, `static/js/components/manifest-dialog.js` (a second button)
**Affected chapters:** guides [execution nodes](../../guides/execution-nodes.md), [API reference](../../guides/api-reference.md), [integration](../../guides/integration.md), [UI catalog](../../guides/ui-catalog.md)

## 1. Context

ADR-103 gave the person a way to answer a question with a text and to carry on in **another** pipeline. A review also needs the plain decision: *Approve* or *Reject*, and the pipeline
that asked goes on from where it asked, with an *If* that reads the decision. A run that waits and survives a restart (card #176, the real resume) is the large change to the engine that
the owner keeps for later. This decision gives the decision a smaller way that needs no suspended run, no state in memory and no held slot (card #178, stage 1b).

## 2. Decision

- **One node, one port.** The Artifact node has a fourth operation, *Ask yes or no*. It has its usual ports; the answer is its **On Pass** output: `true` or `false`, with
  `data.approved` (a boolean) and `data.text` (the note, empty if none). A following *If* or *Switch* decides what a rejection means (`${node.ASK.output}` equals `true`, or
  `${node.ASK.data.approved}`); there is no second connection for it.
- **The run ends at the node.** The question is written as a comment of the kind `question` and the run **ends right after that step as an ordinary finished run** (`done`, note
  *Waiting for the answer to the question asked by "ASK"*). Nothing after the node runs in this run, nothing is suspended, no slot is held. The engine writes the question (not the
  node's executor) because only the engine knows where the run is. A failure to write it (a block that is too large, a comment that is refused) fails the node as usual.
- **What the answer needs is kept in the question**, in a block `task_comments.resume` (JSON, never shown, never read out by the API: a question only carries `approval: true`):
  where it was asked (`pipeline_id`, `stage_id`, `action_id`, `definition_id`, `node_id`) and **the results of the earlier nodes that later nodes refer to** (`references`, by node id) and the variables
  they name (`vars`). They are found by reading the references of the nodes that can run after the asking node (`engine/resume.py`): `${node.NAME…}`, `${(Name)…}`, `${node:ID…}`, `${var.name}` in
  the configuration of the nodes after it in its definition, of all other action definitions and of the pipelines (what a pipeline maps into the inputs of an action). Only what **ran** is carried.
  **Limits, by design:** only references that are spelled out are found. What a node reads without saying so (the earlier results an agent is given as context), a name built at run time and the
  state of a script are not carried. One result is carried whole (up to 512 Ki characters; a larger one by reference: the head of its output with the mark and the place where the whole is held); the whole block at most 4 MiB, else the
  question node fails with a message and nothing is asked. *(Until 2026-12-12 the limits were 20 000 characters a result, `data` dropped over it, and 100 KiB for the block; see the addendum below.)* The results are the stored ones: masked (a secret is `***`) and as short as a node's output is kept (4 KiB). Counters of loops and retries, the state of the
  guards and parallel branches are **not** carried (the real resume of #176 would).
- **Answering** (`POST …/questions/{comment_id}/answer`, `/api/v1`; not by an MCP tool, which never answers, ADR-110): for a yes/no question the body is `{decision: "approve" | "reject", text?}`; `pipeline`, `stage` and `action`
  must **not** be sent (422), and a free-text question takes no decision (422). The answer is a comment of the kind `answer` with `decision` (`approved` or `rejected`); without a note its text is *Approved* or
  *Rejected*. As in ADR-103 **nothing is stored when the run cannot start** (archived card, emergency stop, a run on its way, the parallel limit, 409) and the answer of a start that is refused after all
  is taken away without a trace. One more refusal: **`resume_gone`** (409) when the published version of the pipeline no longer has the pipeline's action or the node that asked.
- **The engine start after a node** (the one real change of the engine): `RunEngine.start(…, resume={block, approved, text})`. The run starts at the stage and the action of the block (as a start there), its context is made from the card, the carried
  results (marked `restored`, they were not run again), the variables and the node's own result, and the action's definition is walked **from the asking node's On Pass connection** instead of from its trigger
  (`_run_definition`), recording that node as the first step (`data.approved`, `data.text`, `data.restored`: the names of what was put back). Then the walk is an ordinary one: the rest of the definition, the actions after it, the stages
  after it. It is used once: a loop back to the action runs it from its trigger. It uses the **published** version (like a rerun), the card keeps its placement, lane and position, `started_by` is the channel of the answer. The node must be in
  the top pipeline that was started, not in one it calls (the node fails with that message).
- **A dry run** skips the question as every write (ADR-086: *would have asked the user this yes or no question*); a node that needs its answer fails with the usual hint to use mock data (ADR-087), which can supply `approved`.
- **The window.** A yes/no question's reply button (the same `rerun` glyph) opens a small form-manifest window (`approval.yaml`, no rail): the question, an optional note, and in the footer **Reject** and **Approve**
  (a second submit button of the shared manifest window). No confirmation. The answered question shows the tag *Approved* or *Rejected* on its answer. The chip *waiting for you* counts it like any open question.

## 3. Consequences

- A review pipeline reads: *Fetch -> Ask yes or no -> If approved -> Apply / Else -> Reject*, in one pipeline, with one run before the question and one after it; the executions list shows both.
- It is **not** the real resume: it fits when what comes after the question needs only what the later nodes name. It breaks no existing run and changes nothing for a pipeline without the operation.
- A pipeline edited between the question and the answer is read in its published version: if the node is gone the answer is refused and the question stays open; if something else changed the run follows the new version.
- Follow-ups: buttons with more than two answers and their own ports, a deadline, a list of open questions on the board, notifications (card #93).

**Addendum (2026-11-28): who answers, and the block of a guard (card #187).** The decision of a yes/no question is not made by MCP (the tool is gone) and not by a tool of an
agent (403 `not_answerable_by_tool`); and a guard's *Ask the user* writes a question with the same block, `kind: "after"`, where an approval goes on after the last completed node and
a rejection starts nothing. See [ADR-110](110-guard-handover-and-questions-are-not-answered-by-tools.md).

## Update (2026-12-02): an answer at the limit waits (card #366, ADR-129)

The run that goes on after the answer is a start like any other: when a limit is reached it is queued (`202`, `run.status: queued`), the answer comment stays on the card and the run begins by itself
([ADR-129](129-execution-queue.md)). The mechanism of this ADR (the run ends at the node, a NEW execution goes on from the block) is unchanged. For a pause *between two actions* (card #365, stage 2) the same execution row can be kept: unlike the
carried block, the execution already holds the whole frozen pipeline and the whole run context.

## Addendum (2026-12-12): a carried result is restored whole, never cut by the carrying

A guard handover (ADR-110) and a question resume lost a result without a word when it was larger than 20,000 characters: its `data` was dropped, its output cut, and a block over 100 KiB made the question fail (the standard length of a content string is 100,000 characters, [ADR-142](142-one-standard-length-for-content-strings-and-long-values-are-files.md)). The block now records its source execution (`execution_id`) and, per carried result, where the whole value is held (`held_in`: the first execution of a chain of resumes). The new run starts from the stored block as before and then restores output and data of the carried results from the steps (`RunNodeResult`) of that execution, exactly like a reference does ([ADR-174](174-a-reference-to-the-output-of-a-node-is-the-whole-output.md), `_restore_whole_outputs`). A result that is large is carried **by reference** in the block (the head of its output with the mark, no data) instead of refusing the question. When the source execution is deleted the new run uses what the block holds, and a step that needs the data that was left out says why (`data_left_out`: "the data of this result was left out when it was carried, and the execution that held it is deleted"). `ENTRY_MAX_CHARS` is 512 Ki characters (twice the standard length is the floor, checked at import) and `TOTAL_MAX_BYTES` is 4 MiB. Tests: `tests/test_content_standard_carrying.py` (a handover and a question with results of 100,000 characters, with data, in a chain, after the source was deleted), `tests/test_resume_block.py`.

