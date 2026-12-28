/* The rules of the Execution tab (settings/run-limits-panel.js) as pure functions, no DOM (tests/js/run-limits-model.test.mjs): which fields a
 * Save sends, where the server's answer is shown and what a lower content length leaves longer. */
import { formatCount } from "../components/content-length-model.js";
import { tn } from "../i18n.js";

/** The limits of a run (ADR-039): every Save sends them, as it always did. */
export const RUN_FIELDS = ["max_steps", "time_limit_minutes", "list_max_items", "loop_max_rounds", "workbench_max_files", "workbench_max_file_kib", "workbench_max_total_kib"];
/** The sizes (ADR-178) the column "Sizes" shows: a Save sends one only when it changed, so an unchanged size is never checked again (a rule the
 * operator's environment breaks later never refuses a change of something else). */
export const SIZE_FIELDS = ["content_max_chars", "value_max_kib", "context_default_kib"];
/** The kinds of saved texts the server measures (`long_texts` of `GET /api/settings/run-limits`, `limits.LONG_TEXT_KINDS`), in the order a sentence names them. */
export const LONG_TEXT_KINDS = ["cards", "comments", "agent_prompts"];
export const FIELDS = [...RUN_FIELDS, ...SIZE_FIELDS];

/**
 * The body of a Save.
 * @param {Record<string, number>} values what the form holds
 * @param {Record<string, number>} saved what the server said last
 * @returns {Record<string, number>}
 */
export function saveBody(values, saved) {
  const body = Object.fromEntries(RUN_FIELDS.map((name) => [name, values[name]]));
  for (const name of SIZE_FIELDS) if (values[name] !== saved?.[name]) body[name] = values[name];
  return body;
}

/** The fields whose number is not the one that was sent: the person typed on while the save was on its way. */
export function editedSince(sent, now) {
  return FIELDS.filter((name) => now[name] !== sent[name]);
}

/**
 * Where a refused Save is said: at the size field it is about, or (`field: null`) in the form's own line.
 * The server answers a broken rule of the sizes with one sentence that names the fields (`context_default_kib 1000 needs value_max_kib ≥ 1000 …`):
 * it goes to the first named field the Save sent, else the first named; a bound of a field (a list of field errors) to that field.
 * @param {{fieldErrors?: Record<string, string>, detail?: unknown, message?: string}} problem the error of `request` (http.js)
 * @param {string[]} sent the fields of the body
 * @returns {{field: string|null, message: string}}
 */
export function placeOfError(problem, sent = []) {
  const errors = Object.entries(problem.fieldErrors ?? {});
  if (errors.length) {
    const [name, message] = errors.find(([key]) => SIZE_FIELDS.includes(key)) ?? errors[0];
    return { field: SIZE_FIELDS.includes(name) ? name : null, message };
  }
  const text = typeof problem.detail === "string" && problem.detail ? problem.detail : problem.message ?? "";
  const named = SIZE_FIELDS.filter((name) => text.includes(name)).sort((a, b) => text.indexOf(a) - text.indexOf(b)); // in the sentence's order
  return { field: named.find((name) => sent.includes(name)) ?? named[0] ?? null, message: text };
}

/**
 * How many saved texts are longer than a content length: the server gives the lengths of those longer than the standard (`long_texts`), so the
 * form counts for the value it holds before it is saved (ADR-178 addendum 4). A text that is longer stays as it is: nothing is cut.
 * @param {Record<string, number[]>|undefined} longTexts the lengths by kind
 * @param {number} most the content length the form holds
 * @returns {{total: number, cards: number, comments: number, agent_prompts: number}}
 */
export function longerThan(longTexts, most) {
  const counts = { total: 0 };
  for (const kind of LONG_TEXT_KINDS) {
    counts[kind] = Number.isFinite(most) ? (longTexts?.[kind] ?? []).filter((length) => length > most).length : 0;
    counts.total += counts[kind];
  }
  return counts;
}

/** The warning at the content length: how many saved texts it leaves longer, by kind, and that they stay whole; null when there are none. */
export function longerWarning(longTexts, most) {
  const counts = longerThan(longTexts, most);
  if (counts.total === 0) return null;
  const parts = LONG_TEXT_KINDS.filter((kind) => counts[kind] > 0).map((kind) => tn(`run_limits.longer_${kind}`, counts[kind]));
  return tn("run_limits.longer_texts", counts.total, { most: formatCount(most), parts: parts.join(", ") });
}
