/* The name and the shape of a field that a mapping creates, without a DOM (ADR-161). The Output node of an action keeps its outputs as a list of fields, and Edit Fields keeps its values
 * as `name = value` rows; a mapping into a place that is not there yet makes the field. The rule of the names is the server's: an output is a name of the profile `data_name` (validation/names.js, at most 30 fields), a variable of Edit Fields `[a-z][a-z0-9_]{0,63}` (engine/fields.py VAR_NAME). The name of a new field is the slug of the node it comes from and of what is
 * mapped (`Agent` and `output` make `agent_output`), the human form `Agent.output` goes into the description. The user may change the name before the field is made. */

import { isName } from "../validation/names.js";

/** The longest name of an output field; the variables of Edit Fields take 64. */
export const OUTPUT_NAME_MAX = 32;
export const VARIABLE_NAME_MAX = 64;
/** The longest description of an output field (graph/field_schema.py MAX_DESCRIPTION_CHARS). */
export const DESCRIPTION_MAX = 300;

const MAPPING_PART = 12; // how much of the mapping name is kept when the node's name is long

/** A text as lowercase letters, digits and single underscores: accents are dropped (ä is a), the German sharp s is ss, every other character is an underscore, the ends are trimmed. */
export function slugOf(text) {
  return String(text ?? "")
    .replace(/ß/g, "ss")
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
}

const trim = (text) => text.replace(/_+/g, "_").replace(/^_+|_+$/g, "");

/** The slug of a node and a mapping name that fits `max` characters: the node's part gives way first, so that what is mapped stays readable. */
function fit(node, mapping, max) {
  if (!node) return trim(mapping.slice(0, max));
  if (!mapping) return trim(node.slice(0, max));
  if (node.length + 1 + mapping.length <= max) return `${node}_${mapping}`;
  const head = node.slice(0, Math.min(node.length, max - 1 - Math.min(mapping.length, MAPPING_PART)));
  return trim(`${head}_${mapping.slice(0, max - 1 - head.length)}`);
}

/**
 * The name for a new field: `<slug of the node>_<slug of the mapping name>`, cut to `max` characters, a letter in front when it would start with a digit, `_2`, `_3` ... when it is taken.
 * @param {{nodeName: string, mappingName: string, taken: Set<string>, max?: number}} what `taken` the names that are there already
 */
export function suggestName({ nodeName, mappingName, taken, max = OUTPUT_NAME_MAX }) {
  let base = fit(slugOf(nodeName), slugOf(mappingName), max) || "field";
  if (!/^[a-z]/.test(base)) base = trim(`f_${base}`.slice(0, max));
  let name = base;
  for (let n = 2; taken.has(name) && n < 10000; n += 1) {
    const suffix = `_${n}`;
    name = trim(base.slice(0, max - suffix.length)) + suffix;
  }
  return name;
}

/** The name of a variable of Edit Fields (engine/fields.py VAR_NAME; the variables a node reports stay lowercase, ADR-186). */
const variableName = (max) => new RegExp(`^[a-z][a-z0-9_]{0,${max - 1}}$`);

/** Why a name cannot be used, as the server would say it: `empty`, `invalid` (no name of the `profile` of validation/names.js; with no profile, the variable rule of Edit Fields: lowercase letters, digits and underscores, starting with a letter, at most `max`) or `exists`; null when it can. */
export function nameProblem(name, { taken, max = OUTPUT_NAME_MAX, profile = null }) {
  const text = String(name ?? "");
  if (text.trim() === "") return "empty";
  if (profile ? !isName(profile, text) || text.length > max : !variableName(max).test(text)) return "invalid";
  return taken.has(text) ? "exists" : null;
}

/** What a mapped value is called: the last step of its path; for a file its file name. */
export function mappingNameOf(path) {
  const text = String(path ?? "");
  return text.startsWith("file:") ? text.slice(5).split("/").at(-1) : text.split(".").at(-1);
}

/** The human form of a value for the description of a field: the node and the path of the value (`Agent.output`), at most 300 characters. */
export function describeValue(nodeName, path) {
  return [...`${nodeName}.${path}`].slice(0, DESCRIPTION_MAX).join("");
}

const FIELD_TYPES = { text: "text", number: "number", flag: "boolean", list: "list" };

/** The type of an Output field for a value of the explorer's type (`text`, `number`, `flag`, `list`, `object`, `any`): anything that is not one of the four is text. */
export const fieldTypeOf = (valueType) => FIELD_TYPES[valueType] ?? "text";
