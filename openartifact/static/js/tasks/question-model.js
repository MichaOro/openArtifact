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

/** A yes/no question (ADR-105): it is answered with Approve or Reject in a small window, not with a text and a target. */
export function isApproval(comment) {
  return isQuestion(comment) && comment.approval === true;
}

/** A free-text question that carries on in the pipeline that asked (ADR-150): it is answered with a text only, in a small window without a target. A question
 * that is neither this nor a yes/no question (one written before) is answered with a text and a target. */
export function isReply(comment) {
  return isQuestion(comment) && comment.continues === true;
}

/** The word a comment of this kind carries as a small tag (null for a normal comment); the caller turns it into text. The answer to a yes/no question says
 * what was decided ("approved", "rejected"). */
export function tagOf(comment) {
  if (isQuestion(comment)) return comment.answered ? "answered" : "question";
  if (comment?.kind === ANSWER) return comment.decision === "approved" || comment.decision === "rejected" ? comment.decision : "answer";
  return null;
}

/** The request of the approval window: which button was pressed (`"primary"` is Approve, `"secondary"` is Reject) and the optional note (left out when blank). */
export function approvalRequest(which, text = "") {
  const request = { decision: which === "secondary" ? "reject" : "approve" };
  if (String(text).trim()) request.text = text;
  return request;
}

/** What the reply window still needs: the answer text (the run goes on in the pipeline that asked, so there is no target). */
export function replyPlan({ text = "" } = {}) {
  const missing = String(text).trim() ? [] : ["text"];
  return { missing, canSend: missing.length === 0 };
}

/** What the answer window still needs: the answer text and the pipeline, the stage and the action that go on (the rail's start target,
 * components/start-target-model.js), none of which is ever filled in for the person (no default, no suggestion). `missing` names them in the order of the window; `canSend` is true when nothing is missing. */
export function answerPlan({ text = "", pipeline = "", stage = "", action = "" } = {}) {
  const missing = [];
  if (!String(text).trim()) missing.push("text");
  if (!pipeline) missing.push("pipeline");
  if (!stage) missing.push("stage");
  if (!action) missing.push("action");
  return { missing, canSend: missing.length === 0 };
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
