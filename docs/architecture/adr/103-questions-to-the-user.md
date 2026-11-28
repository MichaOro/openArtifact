# ADR-103: A question to the user is a comment; the answer starts a new run where the person chooses

**Status:** Accepted  
**Date:** 2026-11-28  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-055](055-comments-on-artifacts.md) (comments get a kind; the Artifact node a third operation), [ADR-095](095-grouped-board-view.md) (the card's chip area)  
**Implemented in:** `comments/questions.py` (open questions), `comments/answer.py` (the flow), `comments/service.py` (`kind`, `answers_id`, `task.questions`), `engine/artifact_runner.py` (*Ask the user*), `engine/runner.py` (`check_can_start`, `retarget`), `tasks/service.py` (`open_questions`, `resolve_target`, `check_can_start`), `api/comments.py` (the answer route), `api/board_tools.py` (`list_open_questions`, `answer_question`), `ui/forms/answer.yaml`, `static/js/tasks/answer-window.js`, `question-model.js`, `comments-tab.js`, `board.js`, `alembic/versions/0074_comment_kinds.py`  
**Affected chapters:** guides [execution nodes](../../guides/execution-nodes.md), [API reference](../../guides/api-reference.md), [integration](../../guides/integration.md), [UI catalog](../../guides/ui-catalog.md)

## 1. Context

A pipeline that reviews something has to be able to ask the person: "Apply this change?". The first idea was a run that waits (a suspended run that survives a restart and goes on at the same
node). The owner decided against it for now (card #173): an application with one user and a database should not hold a run in memory for hours, and a suspended run is the larger change to the
engine (it is kept for the card of the *approval* with buttons, card #178, which needs it). The question is a **comment of the card**, the run ends as usual, and the
**answer starts a new run** at the pipeline, stage and action the person chooses: "Create review" asks, "Apply review" carries on.

## 2. Decision

- **A comment has a kind** (`task_comments.kind`, migration 0074): `comment` (every comment before and every normal one), `question` and `answer`. An answer points at its question
  (`answers_id`, no foreign key, like `execution_id`). A question is **open** while no answer points at it. Comment reads carry `kind`, `answers_id` and, for a question, `answered` and
  `answer_id` (one query for all questions of a list). Questions and answers are normal comments otherwise: Markdown, who wrote them, read-only on an archived card (409 `archived`).
- **The question is written by the Artifact node.** Its operation *Ask the user* writes the text (Markdown; `${node…}`, `${var…}`, `${card…}`: an agent's result field `${node.NAME.data.question}`
  is the question it worked out) as a comment of the kind `question`, under the node's name, and the node **passes on like any node**. Nothing waits and nothing is suspended; the run ends where the
  wiring ends. It is a write: a dry run skips it (ADR-086) and says *would have asked the user this question*.
- **Open questions are derived.** `open_counts` (a leaf module, one grouped query for all cards) gives `open_questions` on every card read like `archived_children`; `GET /api/tasks?open_questions=true`
  (and `/api/v1/artifacts`) lists the cards that have one. Adding or deleting a question or an answer publishes `task.questions` `{task_id, open_questions}`; the board draws the chip from it.
- **The chip.** A card with an open question shows a chip *waiting for you* (tone yellow) in the chip area, **before** the state and label collection, not part of it, with no *Show on card* option
  and not counted against the collection's limit.
- **The reply button.** In the Comments tab a question has a small *Question* tag, a quiet accent on its border and, while it is open on a card that is not archived, an icon-only reply button with the
  `rerun` glyph (the U-turn arrow, the owner's choice) and the tooltip *Reply*. An answer carries the tag *Answer*; an answered question the tag *Question, answered* and no button. An answer that arrives
  marks its question as answered in the open tab at once (`withAnswered`).
- **The answer window is a form manifest** (`ui/forms/answer.yaml`, ADR-065, in the shared manifest dialog): the question read only (the widget `markdown-view`), the answer in the Markdown field of
  the comment box (`markdown-editor`: the textarea with the Markdown bar), and three **required pickers** Pipeline, Stage and Action. They start **empty**: no default, no suggestion, not even where the card
  stands: the person knows the next step and chooses it every time. Stage lists the stages of the chosen pipeline and Action the actions of the chosen stage (a new pipeline clears the two below).
  The button *Answer and continue* is greyed until the answer and all three are filled in. There is no "are you sure", as for any comment. The pickers are the form renderer's `select` widget
  (the shared component of every window), fed with the same data as the rail's fields (`listGraphs`, `listStages`); the rail's popover pickers belong to the card's rail and change the card, which this
  window must not.
- **Answering** (`POST /api/tasks/{ref}/questions/{comment_id}/answer` and the `/api/v1/artifacts` twin; MCP `answer_question`, and `list_open_questions` to find them; body
  `{text, pipeline, stage, action}`, an id, a slug or a name; all three required). One flow for every way in:
  1. the question must exist, be a question and still be open (404, 422, 409 `answered`);
  2. the target is resolved and must fit together (422 `Unknown stage …`);
  3. **what would refuse the start is asked before anything is stored**: an archived card (409 `archived`), the emergency stop (`stopped`), a run on its way (`already being processed`), the limits
     (`parallel_limit`, 429), a target that cannot start (422);
  4. the answer is stored as a comment of the kind `answer`, then the **new run starts** through the normal start path (`started_by` is the channel: `user`, `api` or `mcp`; the snapshot, the version
     recorded since ADR-099, the limits, the observe mode all apply). A start that is refused after all (a race) takes the answer away again without a trace (`discard`: no `comment_deleted` entry).
  So the window stays open with the reason and what was typed, and nothing is stored.
- **The card is not moved.** A normal start keeps the pipeline, stage and action it was started with on the card, so the next start offers the same. The answer's run does **not**: `RunEngine.start(…,
  retarget=False)` leaves the card's own pipeline, stage and action as they are (as a dry run does), and nothing in the answer touches the lane or the position.
- **How the answer reaches the run.** The answer is a comment of the card, so the new run reads it through the Artifact node *Get comments* and the *Context* sources of an agent (the transcript says
  `(user, answer)`; `data.comments[].type` is the kind). A trigger input named `answer` is **not** filled: the inputs of a start are for a dry run only (the engine refuses them for a real one);
  giving a real start inputs is a change of its own.

## 3. Consequences

- Nothing waits: no state in memory, no slot held, nothing lost by a restart. A question stays open for as long as it takes; the chip and the open-questions filter say where the person is needed.
- The person decides the next step every time, so no pipeline has to know which one follows; the price is that a review loop is two pipelines and a click.
- The same service answers from the browser, the integration API and MCP; any of them may answer, and the origin is recorded on the answer and on the run.
- Not here (follow-ups): notifications when a question arrives (card #93), fixed answers with buttons (card #178, which needs the suspended run), a deadline or a reminder, a board filter for the cards
  that wait for the user, and trigger inputs for a real start.
