/* Where a setting takes its text from, without the DOM (ADR-116, addendum 3): nothing, a fixed text, or a field of the card the run belongs to.
 * The stored value stays one string, so what exists keeps working: empty is "none", exactly `${card.NAME}` is "from the card field NAME", and
 * anything else (an address, text with other references in it, a manual `${card.NAME}/suffix`) is a fixed text and is shown as typed. */

export const NONE = "none";
export const FIXED = "fixed";
export const CARD = "card";

/** The name of a card field as the engine reads it (engine/context.py): a lower-case letter, then letters, digits and underscores. */
const POINTER = /^\$\{card\.([a-z][a-z0-9_]{0,31})\}$/;

/** The reference to a card field, as it is stored. */
export const pointerTo = (name) => `\${card.${name}}`;

/** @returns {{mode: string, field: string}} how a stored value reads: `field` is the card field of the mode "card", else "". */
export function readSource(value) {
  const text = String(value ?? "").trim();
  if (!text) return { mode: NONE, field: "" };
  const found = POINTER.exec(text);
  return found ? { mode: CARD, field: found[1] } : { mode: FIXED, field: "" };
}

/** The stored value for a choice: "" for none, the text as typed for a fixed one, the reference for a card field (none chosen yet: ""). */
export function writeSource({ mode, field = "", text = "" }) {
  if (mode === CARD) return field ? pointerTo(field) : "";
  if (mode === FIXED) return String(text ?? "").trim();
  return "";
}

/** The options of the list of card fields: the artifact's fields, and the stored one even when the artifact no longer has it. */
export function fieldChoices(fields, stored) {
  const known = (fields ?? []).map((field) => ({ value: field.name, label: field.label && field.label !== field.name ? `${field.label} (${field.name})` : field.name, missing: false }));
  if (stored && !known.some((choice) => choice.value === stored)) known.push({ value: stored, label: stored, missing: true });
  return known;
}
