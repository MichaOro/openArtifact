/* Writing a mapping into the stored value of a setting, without a DOM (ADR-159). A mapping is a reference in the text of a setting; changing it is changing that text. This model
 * does that on the value as it is stored (ids, not names) and gives back the new value of the same setting: nothing here reads a reference by a grammar of its own. Where a reference
 * stands comes from `occurrencesOf` (mapping-lines-model.js), the one reading of the references: its `path` leads to the text inside the value and its `span` says where in that text.
 *
 * Removal takes out exactly the characters of the reference and, next to the cut, at most one space, so that no stray or double space is left where the reference stood. Words that
 * were apart stay apart, words that touched the reference are not touched and nothing is added. Separators other than a space (a comma, a new line) belong to the text and stay.
 * A value that does not hold the reference at its place any more is not written to: the answer is `null`, and the caller says why.
 *
 * Putting a reference in (`insertReference`, ADR-160) is the other direction: into an empty place the reference is the whole value, into a place that has text it is appended at the end
 * and nothing is overwritten; the maximum length of the setting is kept.
 *
 * `insertIntoPlace` (ADR-161) does the same for a place that is a part of a setting: a row of `name = value` (the inputs of an agent, the fields of Edit Fields, found by the server's own
 * split of a row, `rowsOf`), a line of input files, a part of a condition, the value of a row of changes or of an Output field, and the creation of a row or of an Output field with the
 * reference as its value. It gives back the new stored value of the whole setting, so that the editor writes one setting, as it does for a text. */
import { nameProblem } from "./mapping-field-model.js";
import { isName } from "../validation/names.js";

/** The text at `path` inside a stored value (`[]` is the value itself), or `undefined` when the way leads nowhere or does not end in a text. */
export function textAt(value, path) {
  let here = value;
  for (const step of path) {
    if (here === null || typeof here !== "object" || !(step in here)) return undefined;
    here = here[step];
  }
  return typeof here === "string" ? here : undefined;
}

/** The value with the text at `path` replaced by `text`; only what lies on the way is copied, nothing that was given is changed. */
export function setAt(value, path, text) {
  if (!path.length) return text;
  const [step, ...rest] = path;
  const inner = setAt(value[step], rest, text);
  if (Array.isArray(value)) return value.map((item, at) => (at === step ? inner : item));
  return { ...value, [step]: inner };
}

const SPACE = /[ \t]/;
const isSpace = (char) => char !== undefined && SPACE.test(char);
const isEdge = (char) => char === undefined || char === "\n" || char === "\r"; // the start or the end of the text or of a row

/** What is left of `text` when the characters of `[start, end)` are cut out and, where they leave a space beside the cut, one of those goes too. */
function cut(text, start, end) {
  const before = text.slice(0, start);
  const after = text.slice(end);
  const [left, right] = [before.at(-1), after[0]];
  let rest = before + after;
  if (isSpace(left) && isSpace(right)) rest = before + after.slice(1); // two spaces met at the cut: one of them is enough
  else if (isSpace(left) && isEdge(right)) rest = before.slice(0, -1) + after; // the reference ended its row: no space is left at the end of it
  else if (isEdge(left) && isSpace(right)) rest = before + after.slice(1); // the reference began its row: no space is left at the start of it
  return rest.trim() === "" ? "" : rest;
}

/**
 * The stored value of a setting without one occurrence of a reference.
 * @param {*} value the stored value of the setting (a text, a list, an object such as the tree of conditions), as the node holds it now
 * @param {{key: string, path: (string|number)[], shown: string, span: [number, number]}} occurrence one entry of `occurrencesOf`
 * @returns {*|null} the new value of the same setting, or `null` when it must not be written: the occurrence is of a key that is no setting (starts with an underscore), or the
 *   value does not hold the reference at that place any more (it changed since the line was read)
 */
export function removeOccurrence(value, occurrence) {
  if (String(occurrence.key).startsWith("_")) return null;
  const text = textAt(value, occurrence.path);
  const [start, end] = occurrence.span;
  if (text === undefined || text.slice(start, end) !== occurrence.shown) return null;
  return setAt(value, occurrence.path, cut(text, start, end));
}

/**
 * The stored value of a setting with one reference replaced by another where it stands (ADR-163): the characters of the span are the only ones that change, so the text round it, a row
 * and its name, and everything else of the value are as they were. The maximum length of the place is kept; the value that was given is never changed.
 * @param {*} value the stored value of the setting, as the node holds it now
 * @param {{key: string, path: (string|number)[], shown: string, span: [number, number]}} occurrence one entry of `occurrencesOf`
 * @param {string} reference the reference as it is stored
 * @param {{maxLength?: number|null}} [options] `maxLength` the most characters the text at the place takes
 * @returns {{ok: true, value: *}|{ok: false, reason: "stale"}|{ok: false, reason: "too_long", limit: number, length: number}} `stale`: the occurrence is of a key that is no setting, or the value does
 *   not hold the reference at that place any more (it changed since the line was read)
 */
export function replaceOccurrence(value, occurrence, reference, { maxLength = null } = {}) {
  if (String(occurrence.key).startsWith("_")) return { ok: false, reason: "stale" };
  const text = textAt(value, occurrence.path);
  const [start, end] = occurrence.span;
  if (text === undefined || text.slice(start, end) !== occurrence.shown) return { ok: false, reason: "stale" };
  const next = text.slice(0, start) + reference + text.slice(end);
  const length = lengthOf(next);
  if (maxLength && length > maxLength) return { ok: false, reason: "too_long", limit: maxLength, length };
  return { ok: true, value: setAt(value, occurrence.path, next) };
}

/** The number of characters of a text as the server counts them (`len` of Python: a character outside the first plane is one, not two). */
const lengthOf = (text) => [...text].length;

/**
 * The stored value of a place with a reference put in (ADR-160). Into an empty place the reference is the whole value. Into a place that has text it is appended at the end and nothing
 * of the text is touched: after one space in a place of several lines (a prose field), unless the text ends with white space already, and directly in a single-line place, where a reference
 * may continue an address or a name. The reference is the text the explorer's list gives for a value (`referenceText`, with the id of the node as the save path makes it).
 * @param {*} current the value the place holds now (a text; nothing, `null` or an empty text for an empty place)
 * @param {{multiline: boolean, maxLength: number|null}} place the place (mapping-targets-model.js)
 * @param {string} reference the reference as it is stored
 * @returns {{ok: true, value: string, appended: boolean}|{ok: false, reason: "not_text"}|{ok: false, reason: "too_long", limit: number, length: number}}
 */
export function insertReference(current, place, reference) {
  if (current !== undefined && current !== null && typeof current !== "string") return { ok: false, reason: "not_text" };
  const text = current ?? "";
  const appended = text.trim() !== "";
  const glue = appended && place.multiline && !/\s$/.test(text) ? " " : "";
  const value = appended ? `${text}${glue}${reference}` : reference;
  const length = lengthOf(value);
  if (place.maxLength && length > place.maxLength) return { ok: false, reason: "too_long", limit: place.maxLength, length };
  return { ok: true, value, appended };
}

// ── rows ───────────────────────────────────────────────────────────────

/** What ends a line for the server (`str.splitlines` of Python): a new line, a carriage return, both, and the rarer separators. */
const BREAK = /\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/g;
const ENDS_LINE = /[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]$/;

/** The lines of a text with where each starts and ends (without its line end), the way `splitlines` cuts it: no empty line after a last line end. */
function linesOf(text) {
  const lines = [];
  let start = 0;
  for (const match of text.matchAll(BREAK)) {
    lines.push({ start, end: match.index });
    start = match.index + match[0].length;
  }
  if (start < text.length) lines.push({ start, end: text.length });
  return lines;
}

const VARIABLE_NAME = /^[a-z][a-z0-9_]{0,63}$/; // engine/fields.py VAR_NAME
const VARIABLE_TYPES = ["string", "number", "boolean", "json"]; // engine/fields.py FIELD_TYPES

/** The row a line is, by the server's split (`parse_mapping` of agents/render.py, `parse_typed_fields` of engine/fields.py), or null when the server would refuse the line. */
function namedRow(line, dialect) {
  const equals = line.indexOf("=");
  if (equals < 0) return null;
  const head = line.slice(0, equals);
  const colon = dialect === "field" ? head.indexOf(":") : -1;
  let name = (colon < 0 ? head : head.slice(0, colon)).trim();
  const prefix = dialect === "field" ? "var." : "input.";
  if (name.startsWith(prefix)) name = name.slice(prefix.length);
  if (!(dialect === "field" ? VARIABLE_NAME.test(name) : isName("data_name", name))) return null;
  const type = colon < 0 ? null : head.slice(colon + 1).trim().toLowerCase();
  if (type !== null && !VARIABLE_TYPES.includes(type)) return null;
  const value = line.slice(equals + 1).trim();
  return dialect === "field" ? { name, type, value } : { name, value };
}

/** The line of an input file by the server's split (`parse_input_lines` of runtime/file_paths.py): `{name: null, value}` for a bare reference, else `name = reference`. */
function fileRow(raw) {
  const line = raw.trim();
  let name = null;
  let reference = line;
  if (!line.startsWith("${")) {
    const equals = line.indexOf("=");
    if (equals < 0) return null;
    name = line.slice(0, equals).trim();
    reference = line.slice(equals + 1).trim();
    if (!reference.startsWith("${")) return null;
  }
  return reference.endsWith("}") && reference.split("${").length === 2 ? { name, value: reference } : null;
}

/**
 * The rows of a text of rows as the server reads them, in the order of the lines: `{name, value, start, end}` (and `type` for Edit Fields), `start` and `end` the line in the text. A blank
 * line is no row; a line the server would refuse is skipped (the server refuses the whole text when it is saved, and says why).
 * @param {*} text the stored text of the setting (anything that is no text has no rows)
 * @param {"input"|"field"|"file"} dialect `input` the inputs of an agent, `field` the fields of Edit Fields, `file` the input files of a Code node
 */
export function rowsOf(text, dialect) {
  if (typeof text !== "string") return [];
  const rows = [];
  for (const { start, end } of linesOf(text)) {
    const line = text.slice(start, end);
    if (line.trim() === "") continue;
    const row = dialect === "file" ? fileRow(line) : namedRow(line, dialect);
    if (row) rows.push({ ...row, start, end });
  }
  return rows;
}

// ── putting a reference into a place that is a part of a setting ────────

const refused = (reason) => ({ ok: false, reason });

/** A written text that is at most `maxLength` characters, or the refusal with the limit. */
function fitted(value, place, part, appended) {
  const length = lengthOf(value);
  if (place.maxLength && length > place.maxLength) return { ok: false, reason: "too_long", limit: place.maxLength, length };
  return { ok: true, value, part, appended };
}

/** The text with one more line at its end: after a line end unless it ends with one, and no blank text before it. */
function withLine(text, line) {
  if (text.trim() === "") return line;
  return `${text}${ENDS_LINE.test(text) ? "" : "\n"}${line}`;
}

function intoRow(stored, place, reference, name) {
  if (stored !== undefined && stored !== null && typeof stored !== "string") return refused("not_text");
  const text = stored ?? "";
  const rows = rowsOf(text, place.dialect);
  if (place.kind === "new_row") {
    const problem = nameProblem(name, { taken: new Set(rows.map((row) => row.name)), max: place.create?.max, profile: place.dialect === "field" ? null : "data_name" });
    if (problem) return refused(`name_${problem}`);
  }
  const found = place.kind === "row" ? rows.find((row) => row.name === place.rowName) : null;
  if (!found) {
    const part = `${place.kind === "new_row" ? name : place.rowName} = ${reference}`;
    return fitted(withLine(text, part), place, part, false);
  }
  const line = text.slice(found.start, found.end);
  const appended = found.value !== "";
  const part = appended ? `${line}${reference}` : `${line.slice(0, line.indexOf("=") + 1)} ${reference}`;
  return fitted(text.slice(0, found.start) + part + text.slice(found.end), place, part, appended);
}

function intoFiles(stored, place, reference) {
  if (stored !== undefined && stored !== null && typeof stored !== "string") return refused("not_text");
  return fitted(withLine(stored ?? "", reference), place, reference, false);
}

/** The value at `path` inside a stored value, or `undefined` when the way leads nowhere. */
function valueAt(value, path) {
  let here = value;
  for (const step of path) {
    if (here === null || typeof here !== "object" || !(step in here)) return undefined;
    here = here[step];
  }
  return here;
}

/** The text at `path`; a key that is not there in an object that is (the server leaves out an empty value) reads as an empty text; anything else that is no text is `undefined`. */
function textOrEmpty(value, path) {
  const found = textAt(value, path);
  if (found !== undefined || !path.length) return found;
  const holder = valueAt(value, path.slice(0, -1));
  return holder !== null && typeof holder === "object" && !Array.isArray(holder) && !(path.at(-1) in holder) ? "" : undefined;
}

function intoPath(stored, place, reference) {
  const current = textOrEmpty(stored, place.path);
  if (current === undefined) return refused("not_text");
  const done = insertReference(current, place, reference);
  if (!done.ok) return done;
  return { ok: true, value: setAt(stored, place.path, done.value), part: done.value, appended: done.appended };
}

function intoNewField(stored, place, reference, { name, description = "", fieldType = "text" }) {
  const list = stored ?? [];
  if (!Array.isArray(list)) return refused("not_text");
  if (list.length >= (place.create?.limit ?? Infinity)) return refused("full");
  const problem = nameProblem(name, { taken: new Set(list.map((field) => field?.name)), max: place.create?.max, profile: "data_name" });
  if (problem) return refused(`name_${problem}`);
  return { ok: true, value: [...list, { name, type: fieldType, required: false, description, value: reference }], part: `${name} = ${reference}`, appended: false };
}

/**
 * The stored value of a setting with a reference put into one place of it (ADR-161). What a place is comes from mapping-targets-model.js: `kind` `text` (the whole text, as `insertReference`;
 * a place with no kind is one), `row` (the row `rowName` of a `name = value` text, added when it is not there), `new_row` (a row with the name the user gave), `files` (a new line), `path`
 * (the text at `path` inside a list or a tree) and `new_field` (a new field of an Output). Nothing that is there is overwritten, the maximum length is kept, and the stored value that was
 * given is never changed.
 * @param {*} stored the value the setting holds now
 * @param {object} place the place
 * @param {string} reference the reference as it is stored
 * @param {{name?: string, description?: string, fieldType?: string}} [about] for a new row or field: its name, and for a field its description and type
 * @returns {{ok: true, value: *, part: string, appended: boolean}|{ok: false, reason: string, limit?: number, length?: number}} `part` the new text of the place (the row, the line, the text of the
 *   condition, `name = value` of a new field), `appended` whether text that was there stays before the reference; refusals: `not_text`, `too_long`, `full`, `name_empty`, `name_invalid`, `name_exists`
 */
export function insertIntoPlace(stored, place, reference, about = {}) {
  if (place.kind === "row" || place.kind === "new_row") return intoRow(stored, place, reference, about.name);
  if (place.kind === "files") return intoFiles(stored, place, reference);
  if (place.kind === "path") return intoPath(stored, place, reference);
  if (place.kind === "new_field") return intoNewField(stored, place, reference, about);
  const done = insertReference(stored, place, reference);
  return done.ok ? { ...done, part: done.value } : done;
}
