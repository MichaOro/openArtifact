# ADR-150: *Ask the user* waits for the answer: the run ends at the node and the answer starts a new run from it

**Status:** Accepted
**Date:** 2026-12-07
**Supersedes:** —
**Superseded by:** —
**Amends:** [ADR-103](103-questions-to-the-user.md) (the free-text question ends the run and carries on in its own pipeline), [ADR-105](105-yes-no-question-resumes-the-pipeline.md) (the block and the start after a node serve a second kind of question)
**Amended by:** [ADR-155](155-the-artifact-node-creates-and-removes.md)
**Implemented in:** `engine/artifact_runner.py` (*Ask the user* hands the text to the engine), `engine/resume.py` (`TEXT`, `answer_result`, the block key `answer`), `engine/runner.py` (`_ask_yes_or_no` for both operations, `_ask_plainly`, the start after the node with a text), `comments/answer.py` (`_answer_with_block`), `comments/service.py` and `comments/schemas.py` (`continues`), `graph/preflight.py` (`loop_question`), `graph/nodes/artifact.yaml`, `ui/forms/reply.yaml`, `static/js/tasks/reply-window.js`; no migration (`task_comments.resume` and `.decision` exist since 0075)
**Affected chapters:** guides [execution nodes](../../guides/execution-nodes.md), [API reference](../../guides/api-reference.md), [UI catalog](../../guides/ui-catalog.md)

## 1. Context

*Ask the user* (ADR-103) wrote a question and passed on: nothing waited, the nodes after it ran in the asking run, and the question stayed open on the card. The answer started a new run at
a pipeline, stage and action the person chose. A person who is part of a pipeline (a human in the loop) needs the other thing: the pipeline stops at the question and goes on, from the same node,
when the answer is there. ADR-105 built exactly that for *Ask yes or no*: the run ends at the node, the question carries a block (`task_comments.resume`) with where it was asked and the
results the later nodes read, and the answer starts a new run that goes on after the node.

## 2. Decision

*Ask the user* works like *Ask yes or no*, with one mechanism and no second one:

- **The run ends at the node** as an ordinary finished run (note *Waiting for the answer to the question asked by "ASK"*). The node only hands the rendered text to the engine
  (`data.approval_text`, with `data.free_text`), the engine writes the question with the block (`_ask_yes_or_no`). The block says `answer: "text"`. Nothing after the node runs in the asking run.
- **The answer is a text.** The new run starts in the same pipeline, at the same action and stage, in the **published** version, and goes on from the node's **On Pass** connection. The node's result is the
  text: `output` is the answer text and `data.text` is the answer text; `data.restored` and `data.answer_to_question` are stated as for a yes/no answer; there is no `approved`. A later node reads
  `${node.ASK.output}` or `${node.ASK.data.text}`. Everything ADR-105 says about the carried references, the limits (512 Ki characters per result and 4 MiB in all since 2026-12-12; they were 20 000 characters and 100 KiB), `resume_gone`, the queue at a limit (ADR-129), the
  dry run (skipped like every write, the text now says that the run would have ended there, mock data supplies the result of a node that needs the answer) and the refusals (a called pipeline, a loop) holds the same.
- **The question** reads `continues: true` (and `approval: false`) in the API; the block itself is never read out. A question that has a block and not `answer: "text"` is a yes/no question as before.
- **Answering** (`POST …/questions/{id}/answer`, `/api/v1`; never by a tool, ADR-110): for a question with a block the body is `{text}`, required; `pipeline`, `stage` and `action` must not be sent
  and there is no `decision` (422). The answer is a comment of the kind `answer` with no decision. Nothing is stored when the run cannot start, as in ADR-103.
- **The window** of such a question is small and has no rail: the question, a text field for the answer (required) and one button *Answer* (form manifest `reply.yaml`, English and German). The answered question shows the
  answer as before.
- **Questions without a block stay as they were.** An open question written before this decision has no block: it keeps its window (the answer, and the pipeline, stage and action where the new run
  starts) and its answer path (ADR-103). Nothing in a database is changed. The question that a **guard** asks (consequence *Ask the user*, ADR-110, block `kind: "after"`) is not touched. A node of the action a guard runs is no step of
  the run, so there is nothing to end: it writes a plain question without a block as before and passes on (`_ask_plainly`).
- **A wiring rule.** As for *Ask yes or no*, the check before publishing refuses *Ask the user* in the branch of a loop (`loop_question`): the answer starts a new run, which does not have the loop.

## 3. Consequences

- **Existing pipelines change behaviour on purpose.** In a pipeline that has an *Ask the user* node with connections after it, those nodes (and the actions and stages after the action) no longer run in the asking run: they run
  after the answer, in a new run. The question is the end of the asking run. A pipeline that relied on "ask and carry on at once" must put the question at its end, or ask in a separate pipeline. An *Ask the user* in a
  loop now fails (the check before publishing says so) and one in a pipeline that another pipeline calls fails with the message that it works in the pipeline that was started.
- Open questions written before stay answerable the old way, so no open question of an existing database is lost.
- The old window and the old answer path remain for those questions only; they can be removed when no such question is open any more.
- Not decided: a deadline for an answer, more than one question per run (a second *Ask the user* after the first one runs in the new run, as any node does).
