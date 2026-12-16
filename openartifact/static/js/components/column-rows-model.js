/* The rows of a few text columns and switches as pure functions (components/column-rows.js draws them): nothing here touches the document, so the way a
 * stored form becomes rows and rows become the stored form again is tested on its own. A row is a plain object, a column is `{key, kind, area}`; the
 * functions return a new list and never change the one they were given.
 *
 * Two stored forms are read and written here, both lines or rows of the node's settings:
 *
 *   - **pairs** `name = value`, one a line, the form of the input files of a Code node (ADR-119). A line that is only a reference (`${...}`) is a row with no
 *     name, as the server's parser reads it; blank lines are no rows; a line that is none of these stays a row with that text as its value, so the editor
 *     never loses a line and the server says what is wrong with it. The text written back is `name = value` for a row with a name and the bare value for
 *     one without, so a text that is in that form comes back unchanged;
 *   - **files** one path a line, a `?` at the end for a file that may be left out: the older form of the output files of a Code node (ADR-185), read as the
 *     rows `{path, name, required}` that are stored now. */

/** The width of a column by its area (the stylesheet's grid areas of the list of fields: name, type, extra, required, ...). */
export const WIDTHS = { grip: "2rem", name: "minmax(5.5rem, 1.2fr)", type: "minmax(6rem, 1fr)", required: "3.75rem", extra: "minmax(6rem, 1.4fr)" };

/** The rows of the text `name = value` (see the head of this file). */
export function parsePairs(text) {
  const rows = [];
  for (const raw of String(text ?? "").split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    if (line.startsWith("${")) {
      rows.push({ name: "", value: line });
      continue;
    }
    const at = line.indexOf("=");
    const name = at < 0 ? "" : line.slice(0, at).trim();
    const value = at < 0 ? "" : line.slice(at + 1).trim();
    if (at < 0 || !value.startsWith("${")) rows.push({ name: "", value: line }); // none of the two forms: kept as it is, the server says what is wrong
    else rows.push({ name, value });
  }
  return rows;
}

/** The text of the rows: `name = value`, a row with no name as the bare value, a row with nothing in it left out. */
export function formatPairs(rows) {
  return rows
    .map((row) => ({ name: String(row.name ?? "").trim(), value: String(row.value ?? "").trim() }))
    .filter((row) => row.name || row.value)
    .map((row) => (row.name ? `${row.name} = ${row.value}` : row.value))
    .join("\n");
}

/** The rows `{path, name, required}` of the older text of the output files (one path a line, `?` at the end for an optional one); `name` is empty, which
 * means the path. */
export function parseOutputLines(text) {
  const rows = [];
  for (const raw of String(text ?? "").split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const optional = line.endsWith("?");
    rows.push({ path: optional ? line.slice(0, -1).trimEnd() : line, name: "", required: !optional });
  }
  return rows;
}

/** The rows of a stored list of output files in either form: the rows themselves (as copies), or the older text of lines. */
export function outputRowsOf(stored) {
  if (Array.isArray(stored)) return stored.map((row) => ({ path: row?.path ?? "", name: row?.name ?? "", required: row?.required !== false }));
  return parseOutputLines(stored);
}

/** The rows as they are stored: a row with nothing in it is no row, a name that is the path is none, a row that did not say it is required is. */
export function storedOutputRows(rows) {
  return rows
    .map((row) => ({ path: String(row.path ?? "").trim(), name: String(row.name ?? "").trim(), required: row.required !== false }))
    .filter((row) => row.path || row.name)
    .map((row) => ({ ...row, name: row.name === row.path ? "" : row.name }));
}

/** What is wrong with the output files before a request, as `{code, params}` (the component makes the words), or null: the server checks the paths. */
export function outputRowsProblem(rows) {
  for (let i = 0; i < rows.length; i += 1) {
    const row = rows[i];
    if (!String(row.path ?? "").trim() && String(row.name ?? "").trim()) return { code: "path_missing", params: { n: i + 1 } };
  }
  return null;
}

/** A new row: an empty text in each text column, a switch on (a file, like a field, is required unless the row says it is not), then what `values` says. */
export function blankRow(columns, values = {}) {
  return { ...Object.fromEntries(columns.map((column) => [column.key, column.kind === "switch" ? true : ""])), ...values };
}

export function addRow(list, row) {
  return [...list, row];
}

export function removeRow(list, index) {
  return list.filter((_, i) => i !== index);
}

export function setRow(list, index, key, value) {
  return list.map((row, i) => (i === index ? { ...row, [key]: value } : row));
}

/** The row at `from` moved to place `to` (the others keep their order). */
export function moveRow(list, from, to) {
  if (from === to || from < 0 || to < 0 || from >= list.length || to >= list.length) return list;
  const next = [...list];
  const [moved] = next.splice(from, 1);
  next.splice(to, 0, moved);
  return next;
}

/** The grid of the rows: the columns in order after the handle, the tools (bin and arrows) last. `template` gives each column its width, `row` the areas of
 * the wide layout; the stacked layout of a narrow window is the stylesheet's, which knows the same area names. */
export function columnPlan(columns) {
  const areas = columns.map((column) => column.area);
  const widths = columns.map((column) => column.width ?? WIDTHS[column.area]);
  const line = (area) => `"${[".", ...Array(columns.length).fill(area), "."].join(" ")}"`;
  return {
    template: [WIDTHS.grip, ...widths, "var(--fr-end, 2rem)"].join(" "),
    row: `"${["grip", ...areas, "more"].join(" ")}"`,
    empty: line("."),
  };
}
