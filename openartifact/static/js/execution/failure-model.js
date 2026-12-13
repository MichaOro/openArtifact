/* Why a node failed, as the flow page shows it (no DOM: the pure rules, so a test can hold them). The text of a failure belongs to the node that
 * failed: it is read from the step of that node (its `reason`, else the error of the last round of an agent), never worked out from the name in the
 * note of the execution. A node that runs an action or a pipeline shows what failed inside it. Only where no step says why (an action whose input
 * did not fit, a run that was stopped) the note of the execution is the reason of the node the run ended in.
 *
 * A text of up to INLINE_LIMIT characters is shown whole at the node; a longer one is a short line with the link "Show error" that opens the whole text. */

/** The longest error text that is shown directly at a node (and at the top of the page). */
export const INLINE_LIMIT = 100;

/** The text as a person reads it: trimmed; anything that is no text is none. */
export const clean = (text) => (typeof text === "string" ? text.trim() : "");

/** How a text is shown: the whole text, and whether it needs the link (more than INLINE_LIMIT characters). */
export function shown(text) {
  const full = clean(text);
  return { full, long: full.length > INLINE_LIMIT };
}

/** Why a step failed: its reason, else the error of the last round of an agent whose rounds are in the step; "" when it says nothing. */
export function stepReason(step) {
  const reason = clean(step?.reason);
  if (reason) return reason;
  const turns = Array.isArray(step?.detail?.turns) ? step.detail.turns : [];
  for (let at = turns.length - 1; at >= 0; at -= 1) {
    const error = clean(turns[at]?.error);
    if (error) return error;
  }
  return "";
}

/**
 * What the accessible name of a node says about why it failed and its exit code, each fact once: `reason` is the text the node shows (the server's reason for
 * a Code node that failed is "Exit code N"), `exitText` the exit code in the words of the user's language. A reason that is only the exit code is left
 * out (the fact says it), one that says it and more (a memory limit) stands in for the fact, anything else is its own fact.
 * @param {string|null} reason
 * @param {number|null|undefined} exitCode
 * @param {string|null} exitText
 * @returns {string[]}
 */
export function said(reason, exitCode, exitText) {
  const facts = [];
  const why = clean(reason);
  const code = Number.isInteger(exitCode) ? exitCode : null;
  const only = code !== null && new RegExp(`^exit code ${code}\\.?$`, "i").test(why); // the reason is nothing but the exit code
  const names = code !== null && new RegExp(`\\bexit code ${code}(?!\\d)`, "i").test(why); // the reason names it (and says more)
  if (why && !only) facts.push(why);
  if (exitText && (only || !names)) facts.push(exitText);
  return facts;
}

/**
 * The failures of one visit by node id: `{text, state}` for every entry that failed or where the run was stopped. `entries` are what
 * FlowModel.describe() walked; `inside(entry)` gives the text of what failed inside the visits an entry entered (a node that runs an action);
 * `note` is the note of the execution, the reason of the node a run ended in when nothing else says it.
 * @param {{position: number, id: string, state: string, step: object|null, children: object[]}[]} entries
 * @param {{inside: (entry: object) => string, note: string, last: number}} how `last` is the position of the node the visit ended in
 */
export function visitFailures(entries, { inside, note, last }) {
  const failures = new Map();
  const failed = entries.filter((entry) => entry.state === "fail" || entry.state === "stopped");
  for (const entry of failed) {
    let text = entry.step ? stepReason(entry.step) : "";
    if (!text && entry.children.length) text = inside(entry);
    if (text) failures.set(entry.id, { text, state: entry.state });
  }
  if (!failures.size && clean(note)) {
    // nothing in the visit says why: the run's note is the reason of the node it ended in (an Output that passes a failure on says nothing itself)
    const end = failed.find((entry) => entry.position === last);
    if (end) failures.set(end.id, { text: clean(note), state: end.state });
  }
  return failures;
}

/** The text of the last failure of a map made by visitFailures: where the visit ended. */
export function lastFailure(failures) {
  const all = [...failures.values()];
  return all.length ? all[all.length - 1].text : "";
}

/**
 * What the top of the page says about a run that did not go well: `{state, text}` (the note of the execution, else the reason where the run ended),
 * or null for a run that is done or still going.
 * @param {{status: string, note?: string|null}} execution
 * @param {string} where the text of the last failure of the root visit
 */
export function runFailure(execution, where) {
  if (execution.status !== "failed" && execution.status !== "stopped") return null;
  const text = clean(execution.note) || clean(where);
  return { state: execution.status, text };
}
