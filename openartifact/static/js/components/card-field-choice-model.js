/* Where a setting takes its text from, without the DOM (ADR-116, addendum 3): nothing, a fixed text, a field of the card the run belongs to, or a value
 * of the run (an input that the pipeline maps from an earlier step, the mapping of epic #601: a value computed while the run goes).
 * The stored value stays one string, so what exists keeps working: empty is "none", exactly `${card.NAME}` is "from the card field NAME", exactly
 * `${input.NAME}` is "from the run, the input NAME", and anything else (an address, text with other references in it, a manual `${card.NAME}/suffix`)
 * is a fixed text and is shown as typed. */

import { namePattern } from "../validation/names.js";

export const NONE = "none";
export const FIXED = "fixed";
export const CARD = "card";
export const RUN = "run";

/** The name of a card field as the engine reads it (engine/context.py): a lower-case letter, then letters, digits and underscores; the name of an input is `validation/names.js`. */
const POINTER = /^\$\{card\.([a-z][a-z0-9_]{0,31})\}$/;
const inputPointer = () => new RegExp(`^\\$\\{input\\.(${namePattern("data_name")})\\}$`);

/** The reference to a card field, as it is stored. */
export const pointerTo = (name) => `\${card.${name}}`;

/** The reference to an input of the run, as it is stored. */
export const inputPointerTo = (name) => `\${input.${name}}`;

/** @returns {{mode: string, field: string}} how a stored value reads: `field` is the card field of the mode "card", the input of the mode "run", else "". */
export function readSource(value) {
  const text = String(value ?? "").trim();
  if (!text) return { mode: NONE, field: "" };
  const found = POINTER.exec(text);
  if (found) return { mode: CARD, field: found[1] };
  const input = inputPointer().exec(text);
  return input ? { mode: RUN, field: input[1] } : { mode: FIXED, field: "" };
}

/** The stored value for a choice: "" for none, the text as typed for a fixed one, the reference for a card field or an input of the run (none chosen yet: ""). */
export function writeSource({ mode, field = "", text = "" }) {
  if (mode === CARD) return field ? pointerTo(field) : "";
  if (mode === RUN) return field ? inputPointerTo(field) : "";
  if (mode === FIXED) return String(text ?? "").trim();
  return "";
}

/** The options of the list of card fields: the artifact's fields, and the stored one even when the artifact no longer has it. */
export function fieldChoices(fields, stored) {
  const known = (fields ?? []).map((field) => ({ value: field.name, label: field.label && field.label !== field.name ? `${field.label} (${field.name})` : field.name, missing: false }));
  if (stored && !known.some((choice) => choice.value === stored)) known.push({ value: stored, label: stored, missing: true });
  return known;
}

/** The options of the list of inputs of the run: the inputs the agent declares, and the stored one even when it is not declared (any more). */
export function inputChoices(inputs, stored) {
  const known = (inputs ?? []).filter((input) => input.name).map((input) => ({ value: input.name, label: input.name, missing: false }));
  if (stored && !known.some((choice) => choice.value === stored)) known.push({ value: stored, label: stored, missing: true });
  return known;
}

/** The inputs "From the run" may name: those the agent declares that the pipeline maps, not the ones that come from the artifact. */
export function runInputsOf(declared) {
  return (declared ?? []).filter((input) => input.source !== "artifact");
}
