# ADR-103: A question to the user is a comment; the answer starts a new run where the person chooses

**Status:** Accepted  
**Date:** 2026-11-28  
**Supersedes:** —  
**Superseded by:** —  
**Amended by:** [ADR-105](105-yes-no-question-resumes-the-pipeline.md) (a yes/no question carries on in the same pipeline), [ADR-150](150-ask-the-user-carries-on-after-the-answer.md) (*Ask the user* ends the run and the answer carries on from the node)  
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
- **Answering** (`POST /api/tasks/{ref}/questions/{comment_id}/answer` and the `/api/v1/artifacts` twin; the MCP only has `list_open_questions` to find them, a tool never answers: addendum 6 and ADR-110; body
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

## 4. Addendum 2026-11-28: the start target is a module, and the answer window has the card navigation on its right

The owner looked at the first answer window (three `select` fields under the answer) and asked for the artifact dialog's look: the question and the answer on the left, and **on the right the same
collapsible navigation** with Pipeline, Stage and Action, all empty at first. The three belong together ("the target a run is handed over to"), so they became **one module** that the artifact
dialog uses too, and not a second implementation:

- **`components/start-target-model.js`** (pure, `tests/js/start-target-model.test.mjs`): the cascade (a new pipeline clears stage and action, a new stage clears the action), the lists a level
  offers, `settle` (a target made consistent with what exists; with `autofill` a card is started where it stands or at the first stage and action, without it nothing is ever filled in) and the
  names the entries show. It replaces `choices` and `afterChange` of `question-model.js`.
- **`components/start-target-rail.js`** (`StartTargetRail`): binds the three entries (`[data-card-field="pipeline|stage|action"]`, the markup of `nav.html` from the registry), opens the same popover
  list as the other rail fields (`lane-picker.js`) and **reports** a change (`onChange(value, key, owner)`); it never writes. `tasks/processing.js` (the artifact dialog, `autofill`, saves the
  card's draft) and `tasks/answer-window.js` (`autofill` off, `empty: ""`) both plug it in.
- **A rail slot for manifest windows.** `components/manifest_modal.html` takes `rail=` (entries of the registry): a `modal__layout--rail` with the form and the same `card-nav` aside, expanded at
  first, with the toggle (`CollapsibleNav` got a `defaultState`; the answer window remembers its state under `KEYS.answerRail`). The window declares the size **`rail`** (a form column and the rail,
  46 rem at most; `tests/e2e/test_dialog_sizes.py` lists it), so the answer window stays a form manifest (ADR-065) and needs no exception in `test_window_rule.py`. The popover list is created in the
  answer window (`LanePicker` with that window as its container: an element of the artifact dialog would be below it).
- The three fields are no longer fields of the manifest (`ui/forms/answer.yaml` has the question and the answer); the window asks for all three before it sends (`question-model.js` `answerPlan`)
  and never changes the card: the module only reports. The server flow, the API and MCP are unchanged.


**Addendum 5 (2026-11-28): the toggle of the rail sits at the foot.** In the answer window the collapse button of the rail stood right under the *Action* entry; in the artifact dialog it sits at the bottom of the rail because the actions group (`margin-top: auto`) pushes it down. One rule of the shared rail now covers both: `.card-nav:not(:has(.card-nav__actions)) .card-nav__foot { margin-top: auto }` (task-dialog.css), so a rail without an actions group keeps its toggle at the bottom. No rule for the one window. `tests/e2e/test_questions.py` compares the two (the toggle's bottom edge against the rail's, and a clear gap to the last entry).

**Addendum 6 (2026-11-28): MCP no longer answers (owner's decision, card #187).** "Rückfragen an den User können nur durch den Benutzer selbst beantwortet werden. Ein MCP
kann dies nicht." The MCP tool `answer_question` is removed (and with it the agent's board tool of that name); MCP keeps `list_open_questions`. A request that the engine
makes for an agent's HTTP or MCP tool carries a marker and is refused with 403 `not_answerable_by_tool`; the user's own API call and an HTTP Request node may still answer. This
reverses the statement above that MCP answers as its own channel. See [ADR-110](110-guard-handover-and-questions-are-not-answered-by-tools.md).
