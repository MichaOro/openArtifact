/* The syntax check of a code field, without a DOM: which language a code setting is checked as, what the answer of the check says as a note and as
 * an underlined range of the text, and how big the field is for its lines. The server's side is graph/syntax_checks.py (POST /api/node-types/syntax-check). */
import { t } from "../i18n.js";

/** The least rows the field has, however short its text. */
export const MIN_ROWS = 10;
/** The share of the window's height the field may take before it scrolls inside. */
export const SCREEN_SHARE = 0.7;
/** What a tab is drawn as in a code field (the CSS `tab-size`), for the width a line needs. */
export const TAB_WIDTH = 4;

/**
 * The language a code setting is checked as, or null when it is not checked: the fixed language of the setting, or the value of the select setting it
 * names (else that setting's default). A language the server has no checker for (`syntax.languages`) is not checked.
 * @param {object[]} settings the settings of the node's kind
 * @param {{syntax?: {language?: string, by?: string, languages?: string[]}}} setting the code setting
 * @param {(key: string) => *} valueOf what the node holds for a setting (null: not set)
 */
export function languageOf(settings, setting, valueOf) {
  const syntax = setting.syntax;
  if (!syntax) return null;
  let language = syntax.language ?? null;
  if (language === null && syntax.by) language = valueOf(syntax.by) ?? settings.find((s) => s.key === syntax.by)?.default ?? null;
  if (typeof language !== "string" || !language) return null;
  if (Array.isArray(syntax.languages) && !syntax.languages.includes(language)) return null;
  return language;
}

/** What Tab inserts: four spaces in Python, a tab in a shell text, two spaces in any other code. */
export function indentFor(language) {
  if (language === "python") return "    ";
  if (language === "sh") return "\t";
  return "  ";
}

const whole = (value) => Number.isInteger(value) && value >= 1;

/**
 * The range of the text a result underlines, as character offsets `{start, end, line}` (`end` may equal `start`: a position, the field draws one mark there),
 * or null when there is nothing to underline (not an error, or no line). A column counts characters from 1 (a tab is one); one past the end of its line is the
 * end of the line. Without a column the line is underlined from its first character that is not white space; without an end the range is one character; an
 * end on a later line stops at the end of the first line. A line past the end of the text is its last line.
 * @param {string} text the text as the field holds it (lines end with "\n")
 * @param {{status: string, line?: number|null, column?: number|null, end_line?: number|null, end_column?: number|null}} result
 */
export function rangeOf(text, result) {
  if (!result || result.status !== "error" || !whole(result.line)) return null;
  const lines = text.split("\n");
  const index = Math.min(result.line, lines.length) - 1;
  let offset = 0;
  for (let i = 0; i < index; i += 1) offset += lines[i].length + 1;
  const line = lines[index];
  let start;
  let end;
  if (whole(result.column) && result.line <= lines.length) {
    start = Math.min(result.column - 1, line.length);
    const later = whole(result.end_line) && result.end_line > result.line;
    if (later) end = line.length;
    else if (whole(result.end_column) && result.end_column > result.column) end = Math.min(result.end_column - 1, line.length);
    else end = Math.min(start + 1, line.length);
  } else {
    start = line.length - line.trimStart().length;
    if (start >= line.length) start = 0;
    end = line.length;
  }
  return { start: offset + start, end: offset + Math.max(start, end), line: index + 1 };
}

/** The note under the field for an answer: `{level: "ok" | "error" | "info", text}`. */
export function noteOf(result) {
  if (result.status === "ok") return { level: "ok", text: t("editor.code_syntax.ok") };
  if (result.status === "not_checked") return { level: "info", text: t("editor.code_syntax.not_checked", { message: result.message ?? "" }) };
  const message = result.message ?? "";
  if (!whole(result.line)) return { level: "error", text: message };
  if (whole(result.column)) return { level: "error", text: t("editor.code_syntax.line_column", { line: result.line, column: result.column, message }) };
  return { level: "error", text: t("editor.code_syntax.line", { line: result.line, message }) };
}

/** The rows the field has for its text: one per line (the line after a last newline too: the caret has a row), between the least and `maxRows`. */
export function fitRows(text, maxRows) {
  const lines = text.split("\n").length;
  return Math.min(Math.max(lines, MIN_ROWS), Math.max(maxRows, MIN_ROWS));
}

/** The most rows the field takes on a window of `viewportHeight` pixels with lines of `lineHeight` pixels; never below the least. */
export function maxRowsFor(viewportHeight, lineHeight) {
  if (!(lineHeight > 0)) return MIN_ROWS;
  return Math.max(MIN_ROWS, Math.floor((viewportHeight * SCREEN_SHARE) / lineHeight));
}

/** The width of the longest line in character cells, a tab counting as `tabWidth`. */
export function longestLine(text, tabWidth = TAB_WIDTH) {
  let longest = 0;
  for (const line of text.split("\n")) {
    let width = 0;
    for (const char of line) width += char === "\t" ? tabWidth : 1;
    if (width > longest) longest = width;
  }
  return longest;
}
