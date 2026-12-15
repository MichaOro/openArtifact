/* The list of fields of a schema (ADR-080) as pure functions: nothing here touches the document, so the rules of the list (what a new field
 * starts with, which names are free, what a typed value must be) are tested on their own. A field is `{name, type, required, description,
 * choices?}`; the same rules are the server's (graph/field_schema.py), this only tells the user before a request. The functions return a
 * new list and never change the one they were given. */

import { contentChars } from "../limits.js";

export const NAME_PATTERN = /^[a-z][a-z0-9_]{0,31}$/;
/** The variable of a Code node's code an output value is read from: a plain top-level name, not one the application keeps (the server's `field_schema.VARIABLE`). */
export const VARIABLE_PATTERN = /^[A-Za-z_][A-Za-z0-9_]{0,63}$/;
export const RESERVED_VARIABLES = ["context", "result"];

/** The name a field has: its own, else (a list whose fields name a variable) the variable it is read from. */
export function nameOf(field, withVariable = false) {
  return field.name || (withVariable ? (field.variable ?? "").trim() : "");
}

/** The types and bounds when the server has not said (it does: `Setting.describe`, `field_types`, `field_limits`). A default or a value
 * (`extra_chars`) is a content text: the content length in effect (limits.js, ADR-178). */
export const TYPES = ["text", "number", "boolean", "choice", "list"];
export const LIMITS = {
  name_chars: 32,
  description_chars: 300,
  choices: [2, 20],
  choice_chars: 60,
  get extra_chars() {
    return contentChars();
  },
};
export const MAX_FIELDS = 30;

/** A name no field of the list has: `field`, `field_2`, `field_3` ... */
export function freeName(list, base = "field") {
  const used = new Set(list.map((field) => field.name));
  if (!used.has(base)) return base;
  let n = 2;
  while (used.has(`${base}_${n}`)) n += 1;
  return `${base}_${n}`;
}

/** What a field starts with when it is added; `required` is true for a list whose fields are required unless they say otherwise (the declared outputs of a Code node). */
export function startField(list, required = false) {
  return { name: freeName(list), type: "text", required, description: "" };
}

export function addField(list, required = false) {
  return [...list, startField(list, required)];
}

export function removeField(list, index) {
  return list.filter((_, i) => i !== index);
}

/** The field at `from` moved to place `to` (the others keep their order). */
export function moveField(list, from, to) {
  if (from === to || from < 0 || to < 0 || from >= list.length || to >= list.length) return list;
  const next = [...list];
  const [moved] = next.splice(from, 1);
  next.splice(to, 0, moved);
  return next;
}

/** One property of one field changed; a field that is no choice has no values, a choice starts with none. */
export function setProp(list, index, key, value) {
  return list.map((field, i) => {
    if (i !== index) return field;
    const next = { ...field, [key]: value };
    if (key === "type") {
      if (value === "choice") next.choices = field.choices ?? [];
      else delete next.choices;
    }
    return next;
  });
}

/** The values of a choice as typed: one per line or separated by commas; spaces around a value and empty values are dropped. */
export function parseChoices(text) {
  return text
    .split(/[\n,]/)
    .map((part) => part.trim())
    .filter(Boolean);
}

/** What is wrong with the field at `index` as `{code, params}` (the component makes the text of it), or null. */
export function fieldProblem(list, index, limits = LIMITS, withVariable = false) {
  const field = list[index];
  const place = index + 1;
  const name = nameOf(field, withVariable);
  const variable = withVariable ? (field.variable ?? "").trim() : "";
  if (variable && (!VARIABLE_PATTERN.test(variable) || variable.startsWith("__") || RESERVED_VARIABLES.includes(variable))) return { code: "variable_format", params: { n: place } };
  if (!NAME_PATTERN.test(name)) return { code: "name_format", params: { n: place } };
  if (list.findIndex((other) => nameOf(other, withVariable) === name) !== index) return { code: "name_twice", params: { name } };
  if ((field.description ?? "").length > limits.description_chars) return { code: "description_long", params: { name: field.name, max: limits.description_chars } };
  if (field.type === "choice") {
    const values = field.choices ?? [];
    const [low, high] = limits.choices;
    if (values.length < low || values.length > high) return { code: "choice_count", params: { name: field.name, min: low, max: high } };
    if (values.some((value) => value.length > limits.choice_chars)) return { code: "choice_long", params: { name: field.name, max: limits.choice_chars } };
    if (new Set(values).size !== values.length) return { code: "choice_twice", params: { name: field.name } };
  }
  return null;
}

/** The first problem of the list, or null. */
export function listProblem(list, limits = LIMITS, max = MAX_FIELDS, withVariable = false) {
  if (list.length > max) return { code: "too_many", params: { max } };
  for (let i = 0; i < list.length; i += 1) {
    const problem = fieldProblem(list, i, limits, withVariable);
    if (problem) return problem;
  }
  return null;
}

/** What a row of the wide variant shows besides the compact row (name, type, required, menu): `description` and, for a list with a default, `extra`.
 * A field that has the text shows it; one that has not shows it only after the menu added it (the data does not say that, the row does). */
export function shownOf(field, extra = null) {
  return { description: Boolean(field.description), extra: extra === "default" ? Boolean(field[extra]) : extra === "value" };
}

/** The entries of the row menu, in order: `{key, on}` for description and (inputs only) default, then the deletion. `on` says the text is
 * on the row now, so the entry takes it away; otherwise it adds it. Pure, so the toggling is tested on its own. */
export function menuPlan({ extra = null, shown }) {
  const entries = [{ key: "description", on: Boolean(shown?.description) }];
  if (extra === "default") entries.push({ key: "extra", on: Boolean(shown?.extra) });
  entries.push({ key: "delete", on: false });
  return entries;
}

/** The columns of a field list laid out as one row per field (the wide variant): the columns that are there, in the order of the keyboard, the
 * CSS grid template that gives each its width, and the strings of areas (the row, and the lines under it for a description, a default and a
 * choice's values). The row is compact: handle, name, type, "required" (not for an output), the value of an output (an output always has one)
 * and the menu; the rest comes on lines of its own when a row has it. Pure, so the plan is tested on its own; the component only hands it to
 * the stylesheet. */
const WIDTHS = { grip: "2rem", variable: "minmax(5.5rem, 1.1fr)", name: "minmax(5.5rem, 1.2fr)", type: "8.5rem", required: "3.75rem", extra: "minmax(6rem, 1.4fr)", description: "minmax(9rem, 1.8fr)", more: "2rem" };

/** `inline` says which of the optional texts some row of the list shows ({description, extra}): when the room allows, those become columns of
 * the row (to the right of the compact row, a column for every row, empty where a row has none), so a row stays one line; `inlineTemplate`,
 * `inlineRow` and `inlineChoices` are that layout, the plain ones the stacked layout of a narrow window. */
export function rowPlan({ showRequired = true, extra = null, inline = {}, variable = false } = {}) {
  const columns = ["grip", ...(variable ? ["variable"] : []), "name", "type", ...(showRequired ? ["required"] : []), ...(extra === "value" ? ["extra"] : []), "more"];
  const inner = columns.length - 2; // the columns between the handle and the menu
  const line = (area) => `"${[".", ...Array(inner).fill(area), "."].join(" ")}"`;
  const inlineColumns = [...columns.slice(0, -1)];
  if (extra === "default" && inline.extra) inlineColumns.push("extra");
  if (inline.description) inlineColumns.push("description");
  inlineColumns.push("more");
  const innerInline = inlineColumns.length - 2;
  return {
    columns,
    inlineColumns,
    template: columns.map((c) => WIDTHS[c]).join(" "),
    row: `"${columns.join(" ")}"`,
    inlineTemplate: inlineColumns.map((c) => WIDTHS[c]).join(" "),
    inlineRow: `"${inlineColumns.join(" ")}"`,
    inlineChoices: `"${[".", ...Array(innerInline).fill("choices"), "."].join(" ")}"`,
    isInline: inlineColumns.length > columns.length,
    description: line("description"),
    extra: line(extra === "default" ? "extra" : "."), // the default of an input gets a line; the value of an output is a column of the row (an area may not be in two places)
    choices: line("choices"),
  };
}
