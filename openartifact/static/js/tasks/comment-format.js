/* The pure parts of the Comments tab (ADR-055): how a comment is labelled, whether it was edited, where a run comment
 * links to, and the texts of the tab. No document access: tests/js/comment-format.test.mjs. */

import { t } from "../i18n.js";
/** What a comment's author kind is called and drawn with (an icon from icons.html). */
export const KINDS = {
  user: { label: t("common.user"), icon: "user" },
  api: { label: "API", icon: "plug" },
  mcp: { label: "MCP", icon: "agent" },
  run: { label: t("tasks.comment_format.run"), icon: "play" },
  system: { label: t("common.system"), icon: "settings" },
};

/** How many lines of a comment show before the rest is left to the reader window (card #446); the copy bar's expand control opens it. Twelve: a
 * comment is read in the flow of a conversation, so more than the six of a prompt panel (`ClampedText`) and less than a screen. */
export const COMMENT_LINES = 12;

/** The text of a comment as it was written (the Markdown, not the rendering): what the copy button copies and the reader window shows. */
export function commentText(comment) {
  return typeof comment?.body === "string" ? comment.body : "";
}

/** The kind of a comment; an unknown one is shown by its own name with the neutral icon. */
export function kindOf(comment) {
  return KINDS[comment.author_kind] ?? { label: String(comment.author_kind ?? ""), icon: "message" };
}

/** Whether the text was changed after it was written (the server sets updated_at then). */
export function isEdited(comment) {
  return new Date(comment.updated_at).getTime() > new Date(comment.created_at).getTime();
}

/** Whether the Edit entry is offered: the server says so (`editable`: the caller wrote the comment; an answer and a question never) and a
 * read-only window (an archived card) offers none. The client never guesses who wrote it. */
export function canEdit(comment, { readOnly = false } = {}) {
  return comment?.editable === true && !readOnly;
}

/** Whether the Delete entry is offered: the server says so (`deletable`: the same rule as editing: the caller wrote it; an answer and a question never). */
export function canDelete(comment, { readOnly = false } = {}) {
  return comment?.deletable === true && !readOnly;
}

/** The page of the execution a run comment came from, or null (any other comment, or an execution of no artifact). */
export function runLink(comment, number) {
  if (comment.author_kind !== "run" || !comment.execution_id || number == null) return null;
  return `/artifacts/${encodeURIComponent(number)}/executions/${encodeURIComponent(comment.execution_id)}?from=card:${encodeURIComponent(number)}`;
}

/** "1 comment", "3 comments". */
export function countText(count) {
  return `${count} comment${count === 1 ? "" : "s"}`;
}

/** Comments in the order they are shown: oldest first, newest last; a stable order for equal times. */
export function inOrder(comments) {
  return [...comments].sort((a, b) => a.created_at.localeCompare(b.created_at) || a.id.localeCompare(b.id));
}

/** The comments with this one added or replaced (by id); the order of the list is kept by `inOrder`. */
export function withComment(comments, comment) {
  return inOrder([...comments.filter((c) => c.id !== comment.id), comment]);
}

/** Whether the text typed can be sent: not only white space. */
export function canSend(text) {
  return text.trim().length > 0;
}
