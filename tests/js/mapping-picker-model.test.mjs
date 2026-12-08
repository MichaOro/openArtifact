import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { mappingCandidates } from "../../openartifact/static/js/editor/mapping-model.js";
import { choiceOf, placeNear, valueCount, valueRoot, valueRows } from "../../openartifact/static/js/editor/mapping-picker-model.js";
import { placesOf } from "../../openartifact/static/js/editor/mapping-targets-model.js";

// What the picker of the Mapping tab shows and decides (editor/mapping-picker-model.js): the values of the source node are the explorer's own list, the places are those of
// mapping-targets-model.js, and a choice says what it would write without writing anything.
const DESCRIBED = new Map(JSON.parse(readFileSync(new URL("../fixtures/node-types.json", import.meta.url), "utf8")).map((d) => [d.kind, d]));
const kinds = (kind) => DESCRIBED.get(kind);
const ID = (n) => `00000000-0000-4000-8000-00000000000${n}`;
const [FETCH, ASK] = [ID(1), ID(2)];
const fetch = { id: FETCH, kind: "http", name: "Fetch", config: {} };
const ask = { id: ASK, kind: "http", name: "Ask", config: { url: "http://example.test/", body: "" } };
const nodes = new Map([[FETCH, fetch], [ASK, ask]]);
const candidates = mappingCandidates({ nodes: () => [...nodes.values()], contracts: () => null, answers: () => [] }, { kinds });
const root = valueRoot(candidates, FETCH);
const placeOf = (key, node = ask) => placesOf(node, kinds(node.kind).settings).places.find((p) => p.key === key);
const rowsOf = (query = "", open = []) => valueRows(root, query, new Set(open)).map((r) => [r.entry.label, r.depth, r.expandable, Boolean(r.entry.reference)]);

test("the values of a node are the explorer's own, below the node: the fixed fields, and data as a branch", () => {
  const rows = rowsOf();
  assert.deepEqual(rows.find((r) => r[0] === "output"), ["output", 0, false, true]);
  assert.ok(rows.some((r) => r[0] === "data" && r[2] && !r[3]), "data opens and is no value itself");
  assert.ok(rows.every((r) => r[1] === 0), "a branch that is closed shows nothing below it");
});

test("a branch that was opened shows its values one step lower; a node that leaves nothing has no root", () => {
  const open = rowsOf("", ["node:" + FETCH + "/data"]);
  assert.ok(open.some((r) => r[1] === 1), "the values of data");
  assert.equal(valueRoot(candidates, ID(9)), null);
  assert.deepEqual(valueRows(null, "", new Set()), []);
});

test("a search keeps the values that match, opens the way to them and counts them", () => {
  assert.deepEqual(rowsOf("exit_code").map((r) => r[0]), ["exit_code"]);
  assert.deepEqual(rowsOf("nothing matches this"), []);
  assert.equal(valueCount(root, "exit_code"), 1);
  assert.ok(valueCount(root, "") > 5);
  assert.equal(valueCount(null, ""), 0);
  assert.deepEqual(rowsOf("fetch").length, rowsOf().length, "the name of the node alone shows all its values");
});

test("the availability words of the explorer are not part of the rows: the Mapping tab says nothing about the flow", () => {
  assert.ok(valueRows(root, "", new Set()).every((r) => r.entry.availability === undefined));
});

test("choosing a value for an empty place makes it the whole value, in stored form and as the editor shows it", () => {
  const entry = valueRows(root, "", new Set()).find((r) => r.entry.label === "output").entry;
  const done = choiceOf({ entry, place: placeOf("body"), nodes });
  assert.deepEqual(done, { ready: true, reference: `\${node:${FETCH}.output}`, value: `\${node:${FETCH}.output}`, shown: "${node:Fetch.output}", appended: false });
});

test("choosing a value for a place with text appends it and shows the result with the names of the nodes; the text is not touched", () => {
  const entry = valueRows(root, "", new Set()).find((r) => r.entry.label === "output").entry;
  const done = choiceOf({ entry, place: placeOf("url"), nodes });
  assert.equal(done.shown, "http://example.test/${node:Fetch.output}");
  assert.equal(done.value, `http://example.test/\${node:${FETCH}.output}`);
  assert.equal(done.appended, true);
});

test("a branch is no value; no place, a disabled place and a value that does not fit say why", () => {
  const branch = valueRows(root, "", new Set()).find((r) => r.entry.label === "data").entry;
  const output = valueRows(root, "", new Set()).find((r) => r.entry.label === "output").entry;
  assert.deepEqual(choiceOf({ entry: branch, place: placeOf("url"), nodes }), { ready: false, why: "no_value" });
  assert.deepEqual(choiceOf({ entry: null, place: placeOf("url"), nodes }), { ready: false, why: "no_value" });
  assert.deepEqual(choiceOf({ entry: output, place: null, nodes }), { ready: false, why: "no_place" });
  assert.deepEqual(choiceOf({ entry: output, place: { ...placeOf("url"), disabled: "inherited" }, nodes }), { ready: false, why: "inherited" });
  const full = { ...placeOf("url"), text: "x".repeat(1990), maxLength: 2000 };
  const refused = choiceOf({ entry: output, place: full, nodes });
  assert.deepEqual([refused.ready, refused.why, refused.limit], [false, "too_long", 2000]);
  assert.ok(refused.length > 2000);
});

test("the length that is checked is that of the stored text, where the node is its id and not its name", () => {
  const output = valueRows(root, "", new Set()).find((r) => r.entry.label === "output").entry;
  const stored = `\${node:${FETCH}.output}`.length; // 52: the display form "${node:Fetch.output}" has 20
  const fits = choiceOf({ entry: output, place: { ...placeOf("url"), text: "", maxLength: stored }, nodes });
  const short = choiceOf({ entry: output, place: { ...placeOf("url"), text: "", maxLength: stored - 1 }, nodes });
  assert.deepEqual([fits.ready, short.ready, short.why], [true, false, "too_long"]);
});

// Where the picker stands next to a card.
const VIEW = { width: 1200, height: 800 };
const SIZE = { width: 760, height: 500 };
const CARD = (left, top) => ({ left, top, right: left + 160, bottom: top + 64 });

test("the picker stands below the card when it fits there, above when it does not, clear of the card", () => {
  assert.deepEqual(placeNear(CARD(100, 100), SIZE, VIEW), { left: 100, top: 172, side: "below" });
  assert.deepEqual(placeNear(CARD(100, 600), SIZE, VIEW), { left: 100, top: 92, side: "above" });
});

test("where neither below nor above has room it stands beside the card: right first, then left", () => {
  const view = { width: 1000, height: 560 };
  assert.deepEqual(placeNear(CARD(20, 250), { width: 700, height: 500 }, view), { left: 188, top: 52, side: "right" });
  assert.deepEqual(placeNear(CARD(760, 250), { width: 700, height: 500 }, view), { left: 52, top: 52, side: "left" });
});

test("where it fits nowhere beside the card it stands as low as the window allows, inside it", () => {
  const found = placeNear(CARD(300, 100), { width: 700, height: 500 }, { width: 800, height: 560 });
  assert.equal(found.side, "over");
  assert.ok(found.left >= 8 && found.left + 700 <= 800 - 8 && found.top >= 8 && found.top + 500 <= 560 - 8, JSON.stringify(found));
});
