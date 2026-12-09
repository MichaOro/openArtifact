import test from "node:test";
import assert from "node:assert/strict";
import { occurrencesOf } from "../../openartifact/static/js/editor/mapping-lines-model.js";
import { readFileSync } from "node:fs";
import { insertIntoPlace, insertReference, removeOccurrence, replaceOccurrence, rowsOf, setAt, textAt } from "../../openartifact/static/js/editor/mapping-text-model.js";

// Taking one reference out of the stored value of one setting (editor/mapping-text-model.js). The place of the reference comes from `occurrencesOf`, the one reading of the
// references; here the value is cut at exactly that place and nothing else of it is touched.
const ID = (n) => `00000000-0000-4000-8000-00000000000${n}`;
const [GET, READER] = [ID(1), ID(2)];
const REF = `\${node:${GET}.output}`;
const OTHER = `\${node:${GET}.data.items}`;

const get = { id: GET, kind: "http", name: "Get", config: {} };
const readerWith = (config) => ({ id: READER, kind: "http", name: "Reader", config });
/** The occurrences of the reader, in the order the model reads them. */
const occurrencesIn = (config) => occurrencesOf([get, readerWith(config)]);
/** Remove the occurrence number `at` of the setting `key` from a reader whose config is `config`; the new value of that key (null when it refuses). */
const removed = (config, key, at = 0) => {
  const own = occurrencesIn(config).filter((occurrence) => occurrence.key === key);
  return removeOccurrence(config[key], own[at]);
};

test("a text that is only the reference becomes empty", () => {
  assert.equal(removed({ body: REF }, "body"), "");
});

test("the words around the reference stay, with one space between them where there were two", () => {
  assert.equal(removed({ body: `Hello ${REF} world` }, "body"), "Hello world");
});

test("a reference at the end or at the start of a text takes the one space that joined it", () => {
  assert.equal(removed({ body: `Hello ${REF}` }, "body"), "Hello");
  assert.equal(removed({ body: `${REF} world` }, "body"), "world");
});

test("a reference that touches a word on both sides leaves the two as they were: nothing is added and nothing is joined that was apart", () => {
  assert.equal(removed({ body: `a${REF}b` }, "body"), "ab");
  assert.equal(removed({ body: `a ${REF}b` }, "body"), "a b");
  assert.equal(removed({ body: `Dear ${REF}, thanks` }, "body"), "Dear , thanks"); // a comma is text: it is not guessed to belong to the reference
});

test("two words are never joined by the removal: of two spaces only one goes", () => {
  assert.equal(removed({ body: `one ${REF} two` }, "body"), "one two");
  assert.equal(removed({ body: `one  ${REF}  two` }, "body"), "one   two");
  assert.equal(removed({ body: `one\t${REF}\ttwo` }, "body"), "one\ttwo");
});

test("a new line stays: the reference leaves its row empty, the rows around it are not touched", () => {
  assert.equal(removed({ body: `first\n${REF}\nlast` }, "body"), "first\n\nlast");
  assert.equal(removed({ body: `first ${REF}\nlast` }, "body"), "first\nlast");
});

test("a row `name = value` keeps its name and its sign when its value was the reference", () => {
  assert.equal(removed({ inputs: `ticket = ${REF}` }, "inputs"), "ticket =");
  assert.equal(removed({ inputs: `ticket = ${REF}\nother = 1` }, "inputs"), "ticket =\nother = 1");
  assert.equal(removed({ inputs: `a = 1\nticket = ${REF}` }, "inputs"), "a = 1\nticket =");
});

test("of a row that has more than the reference only the reference goes", () => {
  assert.equal(removed({ inputs: `ticket = Fix ${REF} now` }, "inputs"), "ticket = Fix now");
});

test("a reference that stands several times in a field: only the chosen one goes", () => {
  const config = { body: `${REF} and ${REF}` };
  assert.equal(removed(config, "body", 0), "and " + REF);
  assert.equal(removed(config, "body", 1), REF + " and");
});

test("other references of the same text are left, whether they name the same node or another one", () => {
  const config = { body: `${REF} ${OTHER} ${REF}` };
  assert.equal(removed(config, "body", 2), `${REF} ${OTHER}`);
  assert.equal(removed(config, "body", 1), `${REF} ${REF}`);
  assert.equal(removed(config, "body", 0), `${OTHER} ${REF}`);
  assert.equal(removed({ body: `${OTHER}${REF}` }, "body", 1), OTHER);
});

test("when nothing but white space is left the field is empty, as when its text is cleared in the node window", () => {
  assert.equal(removed({ body: ` ${REF} ` }, "body"), "");
  assert.equal(removed({ body: `\n${REF}\n` }, "body"), "");
});

test("a reference in a condition is taken out of its place in the tree and the rest of the tree is the same object shape", () => {
  const conditions = { type: "group", op: "and", items: [{ left: "x", op: "eq", right: "y" }, { left: REF, op: "eq", right: `v ${OTHER}` }] };
  const next = removed({ conditions }, "conditions", 0);
  assert.deepEqual(next, { type: "group", op: "and", items: [{ left: "x", op: "eq", right: "y" }, { left: "", op: "eq", right: `v ${OTHER}` }] });
  assert.equal(conditions.items[1].left, REF, "the value that was given is not changed");
});

test("a reference in the value of an Output field is taken out of that field only", () => {
  const outputs = [
    { name: "a", type: "text", value: REF },
    { name: "b", type: "text", value: `${REF}!` },
  ];
  assert.deepEqual(removed({ outputs }, "outputs", 1), [outputs[0], { name: "b", type: "text", value: "!" }]);
  assert.deepEqual(removed({ outputs }, "outputs", 0), [{ name: "a", type: "text", value: "" }, outputs[1]]);
});

test("the rows of a list setting (Artifact changes) are cut by their own path", () => {
  const changes = [{ field: "a", value: `x ${REF}` }, { field: "b", value: `${OTHER}` }];
  assert.deepEqual(removed({ changes }, "changes", 0), [{ field: "a", value: "x" }, changes[1]]);
});

test("the occurrence is read again against the value: a value that changed under the line is refused, not cut", () => {
  const occurrence = occurrencesIn({ body: `Hello ${REF}` })[0];
  assert.equal(removeOccurrence(`Hello there ${REF}`, occurrence), null, "the reference moved");
  assert.equal(removeOccurrence("Hello", occurrence), null, "the reference is gone");
  assert.equal(removeOccurrence(`Hello ${OTHER}`, occurrence), null, "another reference stands there now");
  assert.equal(removeOccurrence(null, occurrence), null, "the setting has no text any more");
  assert.equal(removeOccurrence({ not: "a text" }, { ...occurrence, path: ["gone"] }), null, "the way into the value leads nowhere");
});

test("a key that starts with an underscore is never written", () => {
  const occurrence = { ...occurrencesIn({ body: REF })[0], key: "_mock" };
  assert.equal(removeOccurrence(REF, occurrence), null);
  assert.deepEqual(occurrencesIn({ _mock: REF, _cases: [{ text: REF }] }), []);
});

test("an occurrence of another shape of value than its path says is refused", () => {
  const occurrence = occurrencesIn({ outputs: [{ value: REF }] })[0];
  assert.equal(removeOccurrence({ value: REF }, occurrence), null);
});

test("textAt and setAt walk a value by a path and never change what they were given", () => {
  const value = { items: [{ left: "a" }, { left: "b" }] };
  assert.equal(textAt(value, ["items", 1, "left"]), "b");
  assert.equal(textAt(value, ["items", 5, "left"]), undefined);
  assert.equal(textAt("plain", []), "plain");
  const next = setAt(value, ["items", 1, "left"], "c");
  assert.deepEqual(next, { items: [{ left: "a" }, { left: "c" }] });
  assert.equal(next.items[0], value.items[0], "what was not touched is shared");
  assert.equal(value.items[1].left, "b");
  assert.equal(setAt("plain", [], "x"), "x");
});

// Putting one reference into a place (insertReference): into an empty place it is the whole value, into a place with text it is appended at the end and nothing is overwritten.
const prose = { multiline: true, maxLength: null };
const line = { multiline: false, maxLength: null };

test("into an empty place the reference is the whole value", () => {
  assert.deepEqual(insertReference("", prose, REF), { ok: true, value: REF, appended: false });
  assert.deepEqual(insertReference("  \n ", line, REF), { ok: true, value: REF, appended: false });
  assert.deepEqual(insertReference(undefined, line, REF), { ok: true, value: REF, appended: false });
  assert.deepEqual(insertReference(null, line, REF), { ok: true, value: REF, appended: false });
});

test("into a prose place with text it is appended at the end after one space, and nothing of the text changes", () => {
  assert.deepEqual(insertReference("Hello", prose, REF), { ok: true, value: `Hello ${REF}`, appended: true });
  assert.equal(insertReference(`Hello ${OTHER}`, prose, REF).value, `Hello ${OTHER} ${REF}`);
  assert.equal(insertReference("a\nb", prose, REF).value, `a\nb ${REF}`);
});

test("where the text ends with white space no second one is added", () => {
  assert.equal(insertReference("Hello ", prose, REF).value, `Hello ${REF}`);
  assert.equal(insertReference("Hello\n", prose, REF).value, `Hello\n${REF}`);
  assert.equal(insertReference("Hello\t", prose, REF).value, `Hello\t${REF}`);
});

test("into a single-line place with text nothing is put between: a reference may continue an address", () => {
  assert.equal(insertReference("http://example.test/", line, REF).value, `http://example.test/${REF}`);
  assert.equal(insertReference("a", line, REF).value, `a${REF}`);
});

test("the maximum length of the setting is kept: a value that would not fit is refused with the limit, and one that just fits is written", () => {
  const room = REF.length + 3;
  assert.deepEqual(insertReference("abc", { ...line, maxLength: room }, REF), { ok: true, value: `abc${REF}`, appended: true });
  assert.deepEqual(insertReference("abcd", { ...line, maxLength: room }, REF), { ok: false, reason: "too_long", limit: room, length: room + 1 });
  assert.equal(insertReference("", { ...line, maxLength: REF.length - 1 }, REF).reason, "too_long"); // an empty place may be too short for the reference as well
});

test("the length counts characters as the server does, not UTF-16 units", () => {
  const long = "😀".repeat(5); // 5 characters, 10 units
  assert.equal(insertReference(long, { ...line, maxLength: 5 + REF.length }, REF).ok, true);
  assert.equal(insertReference(long, { ...line, maxLength: 4 + REF.length }, REF).ok, false);
});

test("a value that is no text is never written over", () => {
  assert.deepEqual(insertReference({ items: [] }, prose, REF), { ok: false, reason: "not_text" });
  assert.deepEqual(insertReference(7, prose, REF), { ok: false, reason: "not_text" });
});

test("the reference that was put in is read back at the end of the value, where occurrencesOf finds it", () => {
  const done = insertReference("See", prose, REF);
  const [occurrence] = occurrencesIn({ body: done.value }).filter((o) => o.key === "body");
  assert.deepEqual([occurrence.shown, occurrence.span], [REF, [4, 4 + REF.length]]);
  assert.equal(removeOccurrence(done.value, occurrence), "See"); // and takes back to what it was
});

// ── structured places (ADR-161): a row of `name = value`, a part of a condition, a value of a row of changes or of an Output, a new line of files, a new field ──

const ROWS = JSON.parse(readFileSync(new URL("./fixtures/row-grammar.json", import.meta.url), "utf8"));

test("the rows of a text are read as the server reads them: the cases of the fixture the server's test runs too", () => {
  for (const each of ROWS.cases) {
    const found = rowsOf(each.text, each.dialect);
    if (each.error) continue; // the server refuses the whole text: what the editor finds in it is not compared
    assert.deepEqual(
      found.map((row) => (each.dialect === "field" ? { name: row.name, type: row.type, value: row.value } : { name: row.name, value: row.value })),
      each.rows,
      each.name,
    );
  }
});

test("a text that the server refuses never makes the model throw: the rows it can read are listed, the rest is skipped", () => {
  assert.deepEqual(rowsOf("Bad Name = 1\nok = 2\njust words", "input").map((r) => r.name), ["ok"]);
  assert.deepEqual(rowsOf(undefined, "input"), []);
  assert.deepEqual(rowsOf(7, "field"), []);
});

const row = (dialect, rowName, extra = {}) => ({ kind: "row", dialect, rowName, multiline: true, maxLength: null, ...extra });

test("into the row of an empty value the reference is written after the equals sign, the other rows are not touched", () => {
  assert.deepEqual(insertIntoPlace("a = 1\nticket =\nb = 2", row("input", "ticket"), REF), { ok: true, value: `a = 1\nticket = ${REF}\nb = 2`, part: `ticket = ${REF}`, appended: false });
  assert.equal(insertIntoPlace("ticket = ", row("input", "ticket"), REF).value, `ticket = ${REF}`);
  assert.equal(insertIntoPlace("ticket=", row("input", "ticket"), REF).value, `ticket= ${REF}`);
});

test("into a row that has a value the reference is appended to that value, directly, as in any single-line place", () => {
  assert.deepEqual(insertIntoPlace(`ticket = see `, row("input", "ticket"), REF), { ok: true, value: `ticket = see ${REF}`, part: `ticket = see ${REF}`, appended: true });
  assert.equal(insertIntoPlace(`ticket = ${OTHER}\nb = 1`, row("input", "ticket"), REF).value, `ticket = ${OTHER}${REF}\nb = 1`);
});

test("a row is found by the server's split: the prefix, blanks and the type are not part of the name", () => {
  assert.equal(insertIntoPlace("input.ticket = ", row("input", "ticket"), REF).value, `input.ticket = ${REF}`);
  assert.equal(insertIntoPlace("  var.x : number =  ", row("field", "x"), REF).value, `  var.x : number = ${REF}`);
  assert.equal(insertIntoPlace("x: number = 1", row("field", "x"), REF).value, `x: number = 1${REF}`);
  assert.equal(insertIntoPlace("url = http://a:b", row("field", "url"), REF).value, `url = http://a:b${REF}`);
});

test("a row that is not there yet is added at the end: after a new line, without a second one where the text ends with one", () => {
  assert.deepEqual(insertIntoPlace("", row("input", "ticket"), REF), { ok: true, value: `ticket = ${REF}`, part: `ticket = ${REF}`, appended: false });
  assert.equal(insertIntoPlace(undefined, row("input", "ticket"), REF).value, `ticket = ${REF}`);
  assert.equal(insertIntoPlace("  \n", row("input", "ticket"), REF).value, `ticket = ${REF}`);
  assert.equal(insertIntoPlace("a = 1", row("input", "ticket"), REF).value, `a = 1\nticket = ${REF}`);
  assert.equal(insertIntoPlace("a = 1\n", row("input", "ticket"), REF).value, `a = 1\nticket = ${REF}`);
  assert.equal(insertIntoPlace("a = 1\r\n", row("input", "ticket"), REF).value, `a = 1\r\nticket = ${REF}`);
});

test("a row keeps the line ending it had, a line that is not a row is left alone, and the first of two rows of one name takes the reference", () => {
  assert.equal(insertIntoPlace("a = 1\r\nticket =\r\nb = 2", row("input", "ticket"), REF).value, `a = 1\r\nticket = ${REF}\r\nb = 2`);
  assert.equal(insertIntoPlace("just words\nticket =", row("input", "ticket"), REF).value, `just words\nticket = ${REF}`);
  assert.equal(insertIntoPlace("t =\nt = 2", row("input", "t"), REF).value, `t = ${REF}\nt = 2`);
});

test("the maximum length of the text is kept for a row as well, counted on the whole text", () => {
  const text = "a = 1\nticket =";
  const room = text.length + 1 + REF.length;
  assert.equal(insertIntoPlace(text, row("input", "ticket", { maxLength: room }), REF).ok, true);
  assert.deepEqual(insertIntoPlace(text, row("input", "ticket", { maxLength: room - 1 }), REF), { ok: false, reason: "too_long", limit: room - 1, length: room });
});

test("a value that is no text is never written over, in a row too", () => {
  assert.deepEqual(insertIntoPlace({ a: 1 }, row("input", "ticket"), REF), { ok: false, reason: "not_text" });
});

const created = (dialect, extra = {}) => ({ kind: "new_row", dialect, multiline: true, maxLength: null, create: { max: 64 }, ...extra });

test("a new row of Edit Fields is made with the name the user gave, and a name that is not a variable, empty or taken is refused", () => {
  assert.deepEqual(insertIntoPlace("a = 1", created("field"), REF, { name: "agent_output" }), { ok: true, value: `a = 1\nagent_output = ${REF}`, part: `agent_output = ${REF}`, appended: false });
  assert.equal(insertIntoPlace("", created("field"), REF, { name: "x" }).value, `x = ${REF}`);
  assert.deepEqual(insertIntoPlace("", created("field"), REF, { name: "" }), { ok: false, reason: "name_empty" });
  assert.deepEqual(insertIntoPlace("", created("field"), REF, { name: "Agent.output" }), { ok: false, reason: "name_invalid" });
  assert.deepEqual(insertIntoPlace("var.a = 1\nb: json = {}", created("field"), REF, { name: "a" }), { ok: false, reason: "name_exists" });
  assert.deepEqual(insertIntoPlace("b: json = {}", created("field"), REF, { name: "b" }), { ok: false, reason: "name_exists" });
  assert.equal(insertIntoPlace("", created("field"), REF, { name: "a".repeat(64) }).ok, true);
  assert.deepEqual(insertIntoPlace("", created("field"), REF, { name: "a".repeat(65) }), { ok: false, reason: "name_invalid" });
});

test("the input files of a Code node get a new line at the end: one reference to one file, nothing else on it", () => {
  const files = { kind: "files", dialect: "file", multiline: true, maxLength: null };
  const FILE = `\${node:${GET}.file:out.md}`;
  assert.deepEqual(insertIntoPlace("", files, FILE), { ok: true, value: FILE, part: FILE, appended: false });
  assert.equal(insertIntoPlace(`a = ${FILE}`, files, FILE).value, `a = ${FILE}\n${FILE}`);
  assert.equal(insertIntoPlace(`${FILE}\n`, files, FILE).value, `${FILE}\n${FILE}`);
  assert.equal(insertIntoPlace("  \n", files, FILE).value, FILE);
  assert.equal(insertIntoPlace(FILE, { ...files, maxLength: FILE.length * 2 }, FILE).reason, "too_long");
});

const tree = () => ({ type: "group", mode: "all", items: [{ type: "condition", value_type: "string", operator: "equals", left: "", right: "ok" }, { type: "group", mode: "any", items: [{ type: "condition", value_type: "string", operator: "equals", left: "x", right: "" }] }] });
const at = (path, extra = {}) => ({ kind: "path", path, multiline: false, maxLength: 500, ...extra });

test("a part of a condition takes the reference as a single-line text, and the tree around it is kept", () => {
  const before = tree();
  const left = insertIntoPlace(before, at(["items", 0, "left"]), REF);
  assert.deepEqual([left.ok, left.appended, left.part], [true, false, REF]);
  assert.equal(left.value.items[0].left, REF);
  assert.deepEqual(left.value.items[1], before.items[1]);
  assert.equal(before.items[0].left, "", "the stored value was not changed");
  const nested = insertIntoPlace(before, at(["items", 1, "items", 0, "left"]), REF);
  assert.equal(nested.value.items[1].items[0].left, `x${REF}`);
  assert.equal(nested.appended, true);
  assert.equal(insertIntoPlace(before, at(["items", 0, "right"]), REF).value.items[0].right, `ok${REF}`);
});

test("a part of a condition keeps the limit of the condition, and a way that leads to no text is refused", () => {
  assert.deepEqual(insertIntoPlace(tree(), at(["items", 0, "left"], { maxLength: REF.length - 1 }), REF), { ok: false, reason: "too_long", limit: REF.length - 1, length: REF.length });
  assert.deepEqual(insertIntoPlace(tree(), at(["items", 7, "left"]), REF), { ok: false, reason: "not_text" });
  assert.deepEqual(insertIntoPlace(tree(), at(["items", 0]), REF), { ok: false, reason: "not_text" });
});

test("the value of a row of changes or of an Output field is a place at its path as well", () => {
  const changes = [{ change: "state", value: "" }, { change: "add_label", value: "bug" }];
  assert.equal(insertIntoPlace(changes, at([1, "value"]), REF).value[1].value, `bug${REF}`);
  assert.deepEqual(insertIntoPlace(changes, at([0, "value"]), REF).value, [{ change: "state", value: REF }, changes[1]]);
  const outputs = [{ name: "review", type: "text", required: false, description: "", value: "" }];
  assert.equal(insertIntoPlace(outputs, at([0, "value"]), REF).value[0].value, REF);
  // the server leaves the value out of a field that has none: that is an empty place, not a place that holds no text
  const bare = [{ name: "review", type: "text", required: false, description: "" }];
  assert.deepEqual(insertIntoPlace(bare, at([0, "value"]), REF).value, [{ ...bare[0], value: REF }]);
});

// The inputs of an action or pipeline node: a setting of the type `mapping`, an object `{input name: text}` in which the server leaves out an input that has no text.
const input = (name, extra = {}) => ({ kind: "path", path: [name], multiline: false, maxLength: 2000, ...extra });

test("an input whose key is not in the stored object is an empty place: the reference is the whole value and the other inputs are kept", () => {
  const stored = { tone: "formal" };
  const done = insertIntoPlace(stored, input("ticket"), REF);
  assert.deepEqual([done.ok, done.appended, done.part, done.value], [true, false, REF, { tone: "formal", ticket: REF }]);
  assert.deepEqual(stored, { tone: "formal" }, "the stored value was not changed");
  assert.deepEqual(insertIntoPlace({}, input("ticket"), REF).value, { ticket: REF });
  // a key with a text is appended to, directly in a single-line place
  assert.equal(insertIntoPlace({ ticket: "id " }, input("ticket"), REF).value.ticket, `id ${REF}`);
  // a key that holds no text, and a stored value that is no object, take nothing
  assert.deepEqual(insertIntoPlace({ ticket: 5 }, input("ticket"), REF), { ok: false, reason: "not_text" });
  assert.deepEqual(insertIntoPlace(["x"], input("ticket"), REF), { ok: false, reason: "not_text" });
  assert.deepEqual(insertIntoPlace(null, input("ticket"), REF), { ok: false, reason: "not_text" });
});

test("an input keeps its limit of 2000 characters", () => {
  assert.deepEqual(insertIntoPlace({}, input("ticket", { maxLength: REF.length - 1 }), REF), { ok: false, reason: "too_long", limit: REF.length - 1, length: REF.length });
});

test("a reference taken out of the only input that has text leaves an empty text under its key, which the server drops", () => {
  const config = { input_values: { ticket: REF, tone: "formal" } };
  assert.deepEqual(removed(config, "input_values"), { ticket: "", tone: "formal" });
  const spaced = { input_values: { ticket: `${REF} ` } };
  assert.deepEqual(removed(spaced, "input_values"), { ticket: "" });
  // the empty key is an empty place again, so a reference put back is the whole value
  assert.deepEqual(insertIntoPlace({ ticket: "" }, input("ticket"), REF).value, { ticket: REF });
});

test("a reference moves from one input to another inside the object: the new input is made, the old one is emptied", () => {
  const stored = { ticket: REF, tone: "formal" };
  const [occurrence] = occurrencesIn({ input_values: stored });
  const left = removeOccurrence(stored, occurrence);
  assert.deepEqual(insertIntoPlace(left, input("other"), REF).value, { ticket: "", tone: "formal", other: REF });
  const replaced = replaceOccurrence(stored, occurrence, OTHER, { maxLength: 2000 });
  assert.deepEqual([replaced.ok, replaced.value], [true, { ticket: OTHER, tone: "formal" }]);
});

const field = (extra = {}) => ({ kind: "new_field", multiline: false, maxLength: null, create: { max: 32, limit: 30 }, ...extra });
const ABOUT = { name: "agent_output", description: "Agent.output", fieldType: "text" };

test("a new Output field is added to the list with its value in one change: name, type, not required, description and the reference", () => {
  const before = [{ name: "review", type: "text", required: false, description: "", value: "x" }];
  const done = insertIntoPlace(before, field(), REF, ABOUT);
  assert.deepEqual(done.value, [...before, { name: "agent_output", type: "text", required: false, description: "Agent.output", value: REF }]);
  assert.deepEqual([done.ok, done.appended], [true, false]);
  assert.equal(done.part, `agent_output = ${REF}`);
  assert.equal(before.length, 1, "the stored list was not changed");
  assert.equal(insertIntoPlace(undefined, field(), REF, ABOUT).value.length, 1);
  assert.equal(insertIntoPlace([], field(), REF, { ...ABOUT, fieldType: "list" }).value[0].type, "list");
});

test("a new Output field is refused with a name that is empty, not a name or taken, and when the list is full", () => {
  const list = [{ name: "review", type: "text", required: false, description: "", value: "" }];
  assert.deepEqual(insertIntoPlace(list, field(), REF, { ...ABOUT, name: " " }), { ok: false, reason: "name_empty" });
  assert.deepEqual(insertIntoPlace(list, field(), REF, { ...ABOUT, name: "Agent.output" }), { ok: false, reason: "name_invalid" });
  assert.deepEqual(insertIntoPlace(list, field(), REF, { ...ABOUT, name: "review" }), { ok: false, reason: "name_exists" });
  const full = Array.from({ length: 30 }, (_, i) => ({ name: `f${i}`, type: "text", required: false, description: "", value: "" }));
  assert.deepEqual(insertIntoPlace(full, field(), REF, ABOUT), { ok: false, reason: "full" });
  assert.equal(insertIntoPlace(full.slice(1), field(), REF, ABOUT).ok, true);
  assert.deepEqual(insertIntoPlace("not a list", field(), REF, ABOUT), { ok: false, reason: "not_text" });
});

test("a plain place goes through insertIntoPlace as it did through insertReference", () => {
  assert.deepEqual(insertIntoPlace("Hello", { kind: "text", multiline: true, maxLength: null }, REF), { ...insertReference("Hello", prose, REF), part: `Hello ${REF}` });
  assert.deepEqual(insertIntoPlace("Hello", { multiline: true, maxLength: null }, REF).value, `Hello ${REF}`); // a place of step C has no kind
});

// ── putting another reference where one stands (ADR-163) ────────────────
const ALT = `\${node:${GET}.exit_code}`;
/** Replace the occurrence number `at` of the setting `key` of a reader whose config is `config` by `reference`. */
const replaced = (config, key, reference, at = 0, options = {}) => {
  const own = occurrencesIn(config).filter((occurrence) => occurrence.key === key);
  return replaceOccurrence(config[key], own[at], reference, options);
};

test("a reference is replaced where it stands: the text around it, in front and behind, is not touched", () => {
  assert.deepEqual(replaced({ body: `Hello ${REF} world` }, "body", ALT), { ok: true, value: `Hello ${ALT} world` });
  assert.deepEqual(replaced({ body: REF }, "body", ALT), { ok: true, value: ALT });
});

test("of two equal references only the one that was asked for is replaced", () => {
  assert.equal(replaced({ body: `${REF} and ${REF}` }, "body", ALT, 1).value, `${REF} and ${ALT}`);
  assert.equal(replaced({ body: `${REF} and ${REF}` }, "body", ALT, 0).value, `${ALT} and ${REF}`);
});

test("in a row of rows or a part of a tree only that text changes and the rest of the stored value is the same", () => {
  assert.equal(replaced({ inputs: `a = x\nb = ${REF}\nc = y` }, "inputs", ALT).value, `a = x\nb = ${ALT}\nc = y`);
  const tree = { type: "group", items: [{ type: "condition", left: REF, right: "x" }, { type: "condition", left: "y", right: OTHER }] };
  const done = replaced({ conditions: tree }, "conditions", ALT, 1);
  assert.equal(done.value.items[1].right, ALT);
  assert.equal(done.value.items[0].left, REF);
  assert.equal(tree.items[1].right, OTHER, "the value that was given is never changed");
});

test("a value that does not hold the reference where the line was read is not written to: it says it is stale", () => {
  const [occurrence] = occurrencesIn({ body: `Hello ${REF}` });
  assert.deepEqual(replaceOccurrence(`Hi ${REF}`, occurrence, ALT), { ok: false, reason: "stale" });
  assert.deepEqual(replaceOccurrence(undefined, occurrence, ALT), { ok: false, reason: "stale" });
  assert.deepEqual(replaceOccurrence({ body: REF }, occurrence, ALT), { ok: false, reason: "stale" });
});

test("a key that starts with an underscore is no setting and is never written", () => {
  const [occurrence] = occurrencesIn({ body: REF });
  assert.deepEqual(replaceOccurrence(REF, { ...occurrence, key: "_mock" }, ALT), { ok: false, reason: "stale" });
});

test("a replacement that makes the text longer than the setting takes is refused with the limit, counted as the server counts", () => {
  const config = { url: `http://x/${REF}` };
  const length = [...`http://x/${ALT}`].length;
  assert.deepEqual(replaced(config, "url", ALT, 0, { maxLength: length - 1 }), { ok: false, reason: "too_long", limit: length - 1, length });
  assert.equal(replaced(config, "url", ALT, 0, { maxLength: length }).ok, true);
});
