/* The pure parts of the questions to the user (ADR-103): which comments are questions, when one is still open, when the reply button is
 * there, and when the answer window may send. No document access: tests/js/question-model.test.mjs. */

/** The three kinds of a comment (the server's `kind`; a comment without one is a normal comment). */
export const QUESTION = "question";
export const ANSWER = "answer";

/** A comment of the kind question. */
export function isQuestion(comment) {
  return comment?.kind === QUESTION;
}

/** A question that nobody has answered yet. */
export function isOpen(comment) {
  return isQuestion(comment) && !comment.answered;
}

/** Whether a comment shows the reply button: an open question on a card that is not archived (an archived card is read-only). */
export function canReply(comment, { readOnly = false } = {}) {
  return isOpen(comment) && !readOnly;
}

/** The word a comment of this kind carries as a small tag (null for a normal comment); the caller turns it into text. */
export function tagOf(comment) {
  if (isQuestion(comment)) return comment.answered ? "answered" : "question";
  if (comment?.kind === ANSWER) return "answer";
  return null;
}

/** What the answer window still needs: the answer text and the pipeline, the stage and the action that go on, none of which is ever filled
 * in for the person (no default, no suggestion). `missing` names them in the order of the window; `canSend` is true when nothing is missing. */
export function answerPlan({ text = "", pipeline = "", stage = "", action = "" } = {}) {
  const missing = [];
  if (!String(text).trim()) missing.push("text");
  if (!pipeline) missing.push("pipeline");
  if (!stage) missing.push("stage");
  if (!action) missing.push("action");
  return { missing, canSend: missing.length === 0 };
}

/** The choices of the three pickers for what is chosen so far: every pipeline; the stages of the chosen pipeline; the actions of the chosen
 * stage. A level whose parent is not chosen has no choices. `pipelines` are `{id, name}`, `chain` (the stages of the chosen pipeline) `{id, name, actions: [{id, name}]}`. */
export function choices({ pipelines = [], chain = [], pipeline = "", stage = "" } = {}) {
  const pick = (items) => items.map((item) => ({ value: item.id, label: item.name }));
  return {
    pipeline: pick(pipelines),
    stage: pipeline ? pick(chain) : [],
    action: stage ? pick(chain.find((s) => s.id === stage)?.actions ?? []) : [],
  };
}

/** The values after one picker changed: a new pipeline clears the stage and the action, a new stage clears the action. */
export function afterChange(values, key) {
  const next = { ...values };
  if (key === "pipeline") Object.assign(next, { stage: "", action: "" });
  if (key === "stage") next.action = "";
  return next;
}

/** The comments after `comment` arrived (a new one, or a changed one): when it is an answer, the question it answers is answered now (the event of the
 * answer carries only the answer, so the question the tab already shows is updated here). Other comments are returned as they are. */
export function withAnswered(comments, comment) {
  if (comment?.kind !== ANSWER || !comment.answers_id) return comments;
  return comments.map((c) => (c.id === comment.answers_id && isQuestion(c) ? { ...c, answered: true, answer_id: comment.id } : c));
}

/** The number of open questions of a card as the chip says it: null when there is none. */
export function waitingCount(task) {
  const n = Number(task?.open_questions ?? 0);
  return n > 0 ? n : null;
}
