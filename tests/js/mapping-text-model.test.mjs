import test from "node:test";
import assert from "node:assert/strict";
import { occurrencesOf } from "../../openartifact/static/js/editor/mapping-lines-model.js";
import { removeOccurrence, setAt, textAt } from "../../openartifact/static/js/editor/mapping-text-model.js";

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
