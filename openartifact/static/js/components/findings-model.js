/* The list behind the window of the startup findings (card #295; ADR-101 and ADR-106 addenda). Pure: which findings the window shows, how a row is
 * worded, what an acknowledgement elsewhere changes, and when the window opens and closes by itself. The section is components/findings-section.js (of components/system-overlay.js);
 * tests/js/findings-model.test.mjs.
 * What the window of the executions the system ended decides (ADR-106) is not decided twice: the delay after which the window takes a deliberate
 * click (ARM_MS, isArmed) and the pages it may open on (mayShow) come from uncontrolled-model.js and are only re-exported here. */
import { ARM_MS, isArmed, mayShow } from "./uncontrolled-model.js";

export { ARM_MS, isArmed, mayShow };

/** The severities the server names: probably a mistake or a weak setting, and something that may be intended. */
export const SEVERITIES = ["warning", "notice"];

/** A finding the window lists: nobody acknowledged it yet. */
export const isUnseen = (finding) => Boolean(finding) && !finding.acknowledged;

/** The unseen ones, in the server's order (the serious ones first). */
export const unseenOf = (findings) => (findings ?? []).filter(isUnseen);

/** Whether the window is open now: it opens as soon as there is something unseen and closes by itself when the list is empty. */
export const shouldBeOpen = (findings) => unseenOf(findings).length > 0;

/** The list after an event told that these ids were acknowledged (in another tab). */
export const without = (findings, ids) => {
  const gone = new Set(ids ?? []);
  return findings.filter((finding) => !gone.has(finding.id));
};

/**
 * What a row is made of, as plain values (the window turns them into text and elements). Nothing in it can be opened or changed.
 * @param {object} finding a finding of the list
 */
export function rowOf(finding) {
  return {
    id: finding.id,
    code: finding.code,
    severity: SEVERITIES.includes(finding.severity) ? finding.severity : "notice",
    subject: finding.subject ?? "",
    suggestion: finding.suggestion ?? null,
    message: finding.message ?? "",
    seenAt: finding.first_seen_at,
  };
}

/**
 * How a finding is worded in the user's language: the name (and the values) of the headline (the key `findings.headline_<name>`), and of the detail line (`findings.detail_<name>`) when the kind has one of its
 * own. `detail: null` means the sentence of the server is shown as it is (a security warning carries its own advice, in English).
 * @param {object} finding
 * @returns {{headline: {name: string, params: object}, detail: {name: string, params: object} | null}}
 */
export function describe(finding) {
  const subject = finding.subject ?? "";
  switch (finding.code) {
    case "unknown_setting":
      return {
        headline: { name: "unknown_setting", params: { subject } },
        detail: finding.suggestion
          ? { name: "unknown_suggestion", params: { suggestion: finding.suggestion } }
          : { name: "unknown", params: {} },
      };
    case "security_warning":
      return {
        headline: subject
          ? { name: "security_warning", params: { subject } }
          : { name: "security_warning_plain", params: {} },
        detail: null,
      };
    case "runner_directory":
      return {
        headline: { name: "runner_directory", params: { subject } },
        detail: { name: "runner_directory", params: {} },
      };
    case "cleaning_failed":
      return { headline: { name: "cleaning_failed", params: {} }, detail: null };
    case "rule_loop": // the sentence of the server names the card, the lanes and the rules that were switched off
      return { headline: { name: "rule_loop", params: { subject } }, detail: null };
    case "distribution_refused": // the sentence of the server names the distribution, its version and why it is not active
      return { headline: { name: "distribution_refused", params: { subject } }, detail: null };
    case "distribution_start_failed": // a step or task of a distribution failed at the start: the sentence of the server says which and what was stopped
      return { headline: { name: "distribution_start_failed", params: { subject } }, detail: null };
    default:
      return { headline: { name: "other", params: {} }, detail: null };
  }
}
