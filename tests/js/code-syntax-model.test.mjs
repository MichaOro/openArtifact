import assert from "node:assert/strict";
import test from "node:test";
import {
  MIN_ROWS,
  fitRows,
  indentFor,
  languageOf,
  longestLine,
  maxRowsFor,
  noteOf,
  rangeOf,
} from "../../openartifact/static/js/editor/code-syntax-model.js";

const error = (fields) => ({ status: "error", language: "python", message: "invalid syntax", line: null, column: null, end_line: null, end_column: null, ...fields });
const slice = (text, range) => text.slice(range.start, range.end);

test("the underline is the range the checker names: line and column to the end of its range", () => {
  const text = "x = 1\nif x == 1\n    print(x)\n";
  const range = rangeOf(text, error({ line: 2, column: 4, end_line: 2, end_column: 7 }));
  assert.equal(slice(text, range), "x =");
  assert.equal(range.line, 2);
});

test("without an end the underline is one character; without a column it is the line from its first character that is not white space", () => {
  const text = "x = 1\n    y = = 2\nz = 3\n";
  assert.equal(slice(text, rangeOf(text, error({ line: 2, column: 9 }))), "=");
  assert.equal(slice(text, rangeOf(text, error({ line: 2 }))), "y = = 2");
});

test("a tab is one character of the text, so a column counts it once", () => {
  const text = "if x:\n\t\tfoo bar\n";
  const range = rangeOf(text, error({ line: 2, column: 3, end_line: 2, end_column: 6 }));
  assert.equal(slice(text, range), "foo");
});

test("a column past the end of its line is the end of the line: an empty range the field draws as one mark", () => {
  const text = "a = (\nb\n";
  const range = rangeOf(text, error({ line: 1, column: 40, end_line: 1, end_column: 41 }));
  assert.deepEqual([range.start, range.end], [5, 5]);
  assert.equal(slice(text, rangeOf(text, error({ line: 1, column: 5, end_line: 1, end_column: 99 }))), "(", "an end past the line stops at its end");
});

test("a range that ends on a later line stops at the end of the first line", () => {
  const text = "foo(1,\n  2\n";
  assert.equal(slice(text, rangeOf(text, error({ line: 1, column: 4, end_line: 2, end_column: 3 }))), "(1,");
});

test("a line past the end of the text is its last line; a line of no text is the position at its start", () => {
  const text = "x = 1\ny = 2";
  assert.equal(rangeOf(text, error({ line: 9 })).line, 2);
  const blank = "a\n\nb";
  const range = rangeOf(blank, error({ line: 2 }));
  assert.deepEqual([range.start, range.end], [2, 2]);
});

test("a result without a position, an ok and a note that it could not be checked have no underline", () => {
  assert.equal(rangeOf("x", error({})), null);
  assert.equal(rangeOf("x", { status: "ok", language: "python", line: null }), null);
  assert.equal(rangeOf("x", { status: "not_checked", message: "no runner", line: 1 }), null);
});

test("the note says line, column and reason, or what was not checked, or that nothing is wrong", () => {
  assert.deepEqual(noteOf(error({ line: 7, message: "invalid syntax" })), { level: "error", text: "Line 7: invalid syntax" });
  assert.deepEqual(noteOf(error({ line: 7, column: 3, message: "expected ':'" })), { level: "error", text: "Line 7, column 3: expected ':'" });
  assert.deepEqual(noteOf(error({ message: "The text cannot be compiled" })), { level: "error", text: "The text cannot be compiled" });
  assert.deepEqual(noteOf({ status: "ok", language: "sh" }), { level: "ok", text: "No syntax problems" });
  assert.deepEqual(noteOf({ status: "not_checked", message: "The sandbox runner is not reachable" }), {
    level: "info",
    text: "Not checked: The sandbox runner is not reachable",
  });
});

test("the language of a code setting is fixed, or the value of the select setting it names, else that setting's default", () => {
  const settings = [{ key: "language", type: "select", default: "sh", options: ["sh", "python"] }, { key: "code", type: "code", syntax: { by: "language" } }];
  const code = settings[1];
  assert.equal(languageOf(settings, code, () => "python"), "python");
  assert.equal(languageOf(settings, code, () => null), "sh");
  assert.equal(languageOf(settings, { key: "code", syntax: { language: "python" } }, () => "sh"), "python");
  assert.equal(languageOf(settings, { key: "query", type: "code" }, () => "python"), null);
});

test("a language without a checker has no check", () => {
  const settings = [{ key: "language", type: "select", default: "sh" }];
  const code = { key: "code", syntax: { by: "language", languages: ["python", "sh"] } };
  assert.equal(languageOf(settings, code, () => "ruby"), null);
  assert.equal(languageOf(settings, code, () => "sh"), "sh");
});

test("Tab indents four spaces in Python, a tab in a shell text and two spaces elsewhere", () => {
  assert.equal(indentFor("python"), "    ");
  assert.equal(indentFor("sh"), "\t");
  assert.equal(indentFor(null), "  ");
  assert.equal(indentFor("sql"), "  ");
});

test("the field grows with its lines between the least and the most the screen allows", () => {
  assert.equal(MIN_ROWS, 10);
  assert.equal(fitRows("", 30), 10);
  assert.equal(fitRows("a\nb\nc", 30), 10);
  assert.equal(fitRows("x\n".repeat(20), 30), 21, "twenty lines and the empty one after the last newline: the cursor has a row of its own");
  assert.equal(fitRows("x\n".repeat(60), 30), 30);
  assert.equal(fitRows("x\n".repeat(60), 5), 10, "a screen that is very low never takes the field below its least");
});

test("the most rows is a share of the window's height", () => {
  assert.equal(maxRowsFor(1000, 20), 35);
  assert.equal(maxRowsFor(200, 20), 10);
  assert.equal(maxRowsFor(1000, 0), 10, "no line height known: the least");
});

test("the longest line decides the width, a tab counting as the width it is drawn", () => {
  assert.equal(longestLine("ab\nabcdef\nabc"), 6);
  assert.equal(longestLine("\tabc", 4), 7);
  assert.equal(longestLine(""), 0);
});
