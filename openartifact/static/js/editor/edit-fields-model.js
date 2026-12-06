/* The Edit Fields node in its modes, without a DOM (ADR-140): which modes there are, and the live check of the JSON text.
 *
 * `jsonProblem` is the editor's mirror of `parse_json_fields` (engine/fields.py): the same rules in the same order (empty is not a problem yet, a
 * secret, the syntax, an object at the top level, a key written twice, a top-level key that is not a variable name), but it also says WHERE:
 * the line and the column (counted from 1) of the place the server's message is about. The page turns the answer into a sentence
 * (`editor.edit_fields.problem.<code>`, the params fill it in). It reads the text itself, so the line is the same in every browser. */

/** The modes of the node, as the server lists them (the `mode` setting of the kind). */
export const MODES = ["mapping", "json", "markdown"];

/** The settings of the kind that the first register of the window holds itself (the second one shows the rest). */
export const HELD = ["mode", "fields", "json", "markdown_name", "markdown"];

/** The types a row of the Mapping mode may name (`name: type = value`; engine/fields.py `FIELD_TYPES`). A row without one follows the node's *Value types* (`shownType` says what that makes of it). */
export const FIELD_TYPES = ["string", "number", "boolean", "json"];

/** The mode of a node's config; a node stored without one is a Mapping node. */
export function modeOf(config) {
  return config?.mode || "mapping";
}

const VAR_NAME = /^[a-z][a-z0-9_]{0,63}$/;
const NUMBER = /^-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?/;
const ESCAPES = new Set(['"', "\\", "/", "b", "f", "n", "r", "t"]);
const WORDS = ["true", "false", "null"];
const CONSTANTS = ["NaN", "Infinity", "-Infinity"];

class Stop extends Error {
  constructor(code, at, params) {
    super(code);
    this.code = code;
    this.at = at;
    this.params = params;
  }
}

/** The text read into a tree that remembers where each key is: `{type: "object", entries: [{key, at, value}]}`, `{type: "array", items}` or `{type: "value"}`. */
function read(text) {
  let i = 0;
  const skip = () => {
    while (i < text.length && " \t\n\r".includes(text[i])) i++;
  };
  const string = () => {
    const start = i;
    i++;
    let out = "";
    while (i < text.length) {
      const c = text[i];
      if (c === '"') {
        i++;
        return out;
      }
      if (c < " ") throw new Stop("control_character", i);
      if (c === "\\") {
        const next = text[i + 1];
        if (next === "u") {
          if (!/^[0-9a-fA-F]{4}$/.test(text.slice(i + 2, i + 6))) throw new Stop("bad_escape", i);
          out += String.fromCharCode(parseInt(text.slice(i + 2, i + 6), 16));
          i += 6;
          continue;
        }
        if (!ESCAPES.has(next)) throw new Stop("bad_escape", i);
        out += { b: "\b", f: "\f", n: "\n", r: "\r", t: "\t" }[next] ?? next;
        i += 2;
        continue;
      }
      out += c;
      i++;
    }
    throw new Stop("unterminated_string", start);
  };
  const value = () => {
    skip();
    const c = text[i];
    if (c === "{") return object();
    if (c === "[") return array();
    if (c === '"') {
      string();
      return { type: "value" };
    }
    for (const name of CONSTANTS) if (text.startsWith(name, i)) throw new Stop("not_allowed", i, { value: name });
    for (const word of WORDS) {
      if (text.startsWith(word, i)) {
        i += word.length;
        return { type: "value" };
      }
    }
    const number = NUMBER.exec(text.slice(i, i + 400));
    if (number) {
      i += number[0].length;
      return { type: "value" };
    }
    throw new Stop("expected_value", i);
  };
  const object = () => {
    i++;
    const entries = [];
    skip();
    if (text[i] === "}") {
      i++;
      return { type: "object", entries };
    }
    for (;;) {
      skip();
      if (text[i] !== '"') throw new Stop("expected_key", i);
      const at = i;
      const key = string();
      skip();
      if (text[i] !== ":") throw new Stop("expected_colon", i);
      i++;
      entries.push({ key, at, value: value() });
      skip();
      if (text[i] === ",") {
        i++;
        continue;
      }
      if (text[i] === "}") {
        i++;
        return { type: "object", entries };
      }
      throw new Stop("expected_comma_or_end", i);
    }
  };
  const array = () => {
    i++;
    const items = [];
    skip();
    if (text[i] === "]") {
      i++;
      return { type: "array", items };
    }
    for (;;) {
      items.push(value());
      skip();
      if (text[i] === ",") {
        i++;
        continue;
      }
      if (text[i] === "]") {
        i++;
        return { type: "array", items };
      }
      throw new Stop("expected_comma_or_end", i);
    }
  };
  const tree = value();
  skip();
  if (i < text.length) throw new Stop("extra_text", i);
  return tree;
}

/** The first key written twice, in the order of the server's check: the keys of an object before what is inside it. */
function duplicate(tree, path) {
  if (tree.type === "array") {
    for (const [index, item] of tree.items.entries()) {
      const found = duplicate(item, `${path}[${index}]`);
      if (found) return found;
    }
    return null;
  }
  if (tree.type !== "object") return null;
  const seen = new Set();
  for (const entry of tree.entries) {
    if (seen.has(entry.key)) return { entry, path: `${path}.${entry.key.slice(0, 40)}` };
    seen.add(entry.key);
  }
  for (const entry of tree.entries) {
    const found = duplicate(entry.value, `${path}.${entry.key.slice(0, 40)}`);
    if (found) return found;
  }
  return null;
}

function place(text, at) {
  const before = text.slice(0, at).split("\n");
  return { line: before.length, column: before[before.length - 1].length + 1 };
}

/**
 * What is wrong with the JSON text of the JSON mode, or null: nothing written yet, or a text the server accepts.
 * @returns {{code: string, line: number, column: number, params?: object}|null}
 */
export function jsonProblem(text) {
  const source = String(text ?? "");
  if (source.trim() === "") return null;
  const secret = source.indexOf("${secret");
  if (secret >= 0) return { code: "secret", ...place(source, secret) };
  let tree;
  try {
    tree = read(source);
  } catch (error) {
    if (!(error instanceof Stop)) throw error;
    return { code: error.code, ...place(source, error.at), ...(error.params ? { params: error.params } : {}) };
  }
  if (tree.type !== "object") return { code: "not_object", ...place(source, source.search(/\S/)) };
  const twice = duplicate(tree, "$");
  if (twice) return { code: "duplicate_key", ...place(source, twice.entry.at), params: { key: twice.entry.key.slice(0, 40), path: twice.path } };
  for (const entry of tree.entries) {
    if (!VAR_NAME.test(entry.key)) {
      return { code: "bad_key", ...place(source, entry.at), params: { key: entry.key.slice(0, 40), path: `$.${entry.key.slice(0, 40)}` } };
    }
  }
  return null;
}

/** The top-level keys of a JSON text the server accepts, in order; none for text that is not valid yet. */
export function jsonKeys(text) {
  const source = String(text ?? "");
  if (source.trim() === "" || jsonProblem(source)) return [];
  return read(source).entries.map((entry) => entry.key);
}

// ── the rows of the Mapping mode ─────────────────────────────────────

/** The `fields` text as rows `{name, type, value}` (`type` is "" for a row without one); a line without "=" is a row with no value yet, and the
 * type is read as the server reads it (case does not matter). The colon is looked for left of the first "=" only, so a value may hold any colon. */
export function parseRows(text) {
  return String(text ?? "")
    .split("\n")
    .filter((line) => line.trim() !== "")
    .map((line) => {
      const equals = line.indexOf("=");
      const head = equals < 0 ? line : line.slice(0, equals);
      const colon = head.indexOf(":");
      return {
        name: (colon < 0 ? head : head.slice(0, colon)).trim().replace(/^var\./, ""),
        type: colon < 0 ? "" : head.slice(colon + 1).trim().toLowerCase(),
        value: equals < 0 ? "" : line.slice(equals + 1).trim(),
      };
    });
}

/** The type a row shows in the window: its own, or for a row stored without one what the node's *Value types* make of its value, as the server reads
 * it (engine/fields.py `_typed`): with `detect` a JSON number, `true`/`false`, `null`, an object or a list is that (null, an object and a list
 * are "json"), anything else text; with `text` (the default) everything is text. A value with a `${...}` reference is not known before the run, so
 * it shows String. Showing a type writes nothing: the row keeps no type until the user chooses one. */
export function shownType(row, valueTypes) {
  if (row.type) return row.type;
  if (valueTypes !== "detect") return "string";
  const text = String(row.value ?? "").trim();
  if (!text || !'-0123456789tfn[{"'.includes(text[0]) || text.includes("${")) return "string";
  let found;
  try {
    found = JSON.parse(text);
  } catch {
    return "string";
  }
  if (typeof found === "number") return "number";
  if (typeof found === "boolean") return "boolean";
  return typeof found === "string" ? "string" : "json"; // a quoted JSON text stays the text as written
}

const isEmpty = (row) => row.name.trim() === "" && row.value.trim() === "";

/** The rows as the `fields` text: one line each, `name = value` or `name: type = value`; a row with neither name nor value is no line. */
export function formatRows(rows) {
  return rows
    .filter((row) => !isEmpty(row))
    .map((row) => `${row.name.trim()}${row.type ? `: ${row.type}` : ""} = ${row.value.trim()}`.trimEnd())
    .join("\n");
}

/** A name no row has: `field`, `field_2`, `field_3` ... */
function freeName(rows) {
  const used = new Set(rows.map((row) => row.name));
  if (!used.has("field")) return "field";
  let n = 2;
  while (used.has(`field_${n}`)) n += 1;
  return `field_${n}`;
}

export const addRow = (rows) => [...rows, { name: freeName(rows), type: "", value: "" }];
export const removeRow = (rows, index) => rows.filter((_, i) => i !== index);
export const setRow = (rows, index, key, value) => rows.map((row, i) => (i === index ? { ...row, [key]: value } : row));

/** The row at `from` moved to place `to`; the same list when either place is not there. */
export function moveRow(rows, from, to) {
  if (from === to || from < 0 || to < 0 || from >= rows.length || to >= rows.length) return rows;
  const next = [...rows];
  const [moved] = next.splice(from, 1);
  next.splice(to, 0, moved);
  return next;
}

/** What is wrong with the rows as `{code, params}` (the component says it in words), or null: the server's rules for a name, a name twice and a
 * type, so the user hears it before a request. The number is the place among the rows that are lines. */
export function rowsProblem(rows) {
  const seen = new Set();
  let n = 0;
  for (const row of rows) {
    if (isEmpty(row)) continue;
    n += 1;
    const name = row.name.trim().replace(/^var\./, "");
    if (!VAR_NAME.test(name)) return { code: "name_format", params: { n } };
    if (row.type && !FIELD_TYPES.includes(row.type)) return { code: "type", params: { n, type: row.type.slice(0, 40) } };
    if (seen.has(name)) return { code: "name_twice", params: { name } };
    seen.add(name);
  }
  return null;
}
