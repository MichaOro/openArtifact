/* What the line under a card number says (the pure part of card-ref.js, ADR-111 add. 1). A field that takes the number of a card
 * (the card another card is changed, the parent of a change) shows what the number points at, so the user sees that the mapping worked:
 * the number and the title; "no card with this number"; an archived card marked as such. A text that is not a plain number (a
 * ${node...} reference) is resolved only when the pipeline runs: nothing is looked up for it and the line says so. */

/** A plain card number: digits, as the user typed them (a leading # is allowed and not part of the number). */
const NUMBER = /^#?(\d{1,9})$/;

/**
 * What a typed text is.
 * @param {string} text
 * @returns {{kind: "empty"|"number"|"expression", number?: number}}
 */
export function classify(text) {
  const trimmed = String(text ?? "").trim();
  if (!trimmed) return { kind: "empty" };
  const match = NUMBER.exec(trimmed);
  return match ? { kind: "number", number: Number(match[1]) } : { kind: "expression" };
}

/**
 * The line to show.
 * @param {string} text what is typed
 * @param {{found: boolean, title?: string, archived?: boolean}|"failed"|null|undefined} result what the lookup gave: undefined or null while
 *   it is not known yet, "failed" when the lookup could not be made
 * @returns {{tone: "none"|"quiet"|"error", key: string, number?: number, title?: string, archived?: boolean}}
 *   `key`: which words (i18n `components.card_ref.<key>`); `none`: no line
 */
export function lineOf(text, result) {
  const what = classify(text);
  if (what.kind === "empty") return { tone: "none", key: "empty" };
  if (what.kind === "expression") return { tone: "quiet", key: "expression" };
  if (result === "failed") return { tone: "quiet", key: "failed", number: what.number };
  if (!result) return { tone: "quiet", key: "looking", number: what.number };
  if (!result.found) return { tone: "error", key: "missing", number: what.number };
  return { tone: "quiet", key: "found", number: what.number, title: result.title ?? "", archived: Boolean(result.archived) };
}
