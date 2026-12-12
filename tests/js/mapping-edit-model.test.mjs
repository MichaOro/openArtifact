import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { mappingCandidates } from "../../openartifact/static/js/editor/mapping-model.js";
import { occurrencesOf } from "../../openartifact/static/js/editor/mapping-lines-model.js";
import { valueRoot, valueRows } from "../../openartifact/static/js/editor/mapping-picker-model.js";
import { placesOf } from "../../openartifact/static/js/editor/mapping-targets-model.js";
import { entryOfOccurrence, openIdsFor, placeOfOccurrence, planEdit } from "../../openartifact/static/js/editor/mapping-edit-model.js";

// Editing and moving a mapping without a DOM (editor/mapping-edit-model.js): which value and which place an occurrence of a reference stands for, and what changing the value, the place
// or both writes. A change is a list of patches `{nodeId, key, before, after}` in the order they are written: the new place first, then the old one is cleared.
const DESCRIBED = new Map(JSON.parse(readFileSync(new URL("../fixtures/node-types.json", import.meta.url), "utf8")).map((d) => [d.kind, d]));
const kinds = (kind) => DESCRIBED.get(kind);
const ID = (n) => `00000000-0000-4000-8000-00000000000${n}`;
const [FETCH, ASK, OTHER, OUT, CHECK] = [ID(1), ID(2), ID(3), ID(4), ID(5)];
const ref = (id, path) => `\${node:${id}.${path}}`;
const field = (name, value = "") => ({ name, type: "text", required: false, description: "", value });

function world(overrides = {}) {
  const list = [
    { id: FETCH, kind: "http", name: "Fetch", config: {} },
    { id: ASK, kind: "http", name: "Ask", config: { url: "http://example.test/", headers: "X-A: 1", body: `Say ${ref(FETCH, "output")} now` } },
    { id: OTHER, kind: "http", name: "Other", config: { url: "", body: "" } },
    { id: OUT, kind: "output", name: "Result", config: { outputs: [field("first", ref(FETCH, "output")), field("second")] } },
    { id: CHECK, kind: "if", name: "Check", config: { conditions: { type: "group", operator: "and", items: [{ type: "condition", left: ref(FETCH, "output"), operator: "equals", value_type: "text", right: "" }] } } },
  ];
  for (const [id, config] of Object.entries(overrides)) list.find((node) => node.id === id).config = config;
  return new Map(list.map((node) => [node.id, node]));
}
const placesFor = (node) => placesOf(node, kinds(node.kind).settings);
const candidatesOf = (nodes) => mappingCandidates({ nodes: () => [...nodes.values()], contracts: () => null, answers: () => [] }, { kinds });
const treeEntry = (nodes, sourceId, path) => {
  const open = new Set(valueRows(valueRoot(candidatesOf(nodes), sourceId), "", new Set()).map((row) => row.id));
  return valueRows(valueRoot(candidatesOf(nodes), sourceId), "", open).find((row) => row.entry.path === path)?.entry;
};
const occurrenceIn = (nodes, reader, key, at = 0) => occurrencesOf(nodes).filter((o) => o.reader === reader && o.key === key)[at];
const plan = (nodes, occurrence, rest) => planEdit({ occurrence, nodes, placesOf: placesFor, sourceName: "Fetch", entry: null, changed: false, ...rest });

test("an occurrence stands for the value of its source: the entry of the tree whose path the reference spells, or none when the tree has no such value", () => {
  const nodes = world({ [ASK]: { body: `${ref(FETCH, "output")} ${ref(FETCH, "data.status")} ${ref(FETCH, "data.nothing.here")}` } });
  const root = valueRoot(candidatesOf(nodes), FETCH);
  const found = (at) => entryOfOccurrence(root, occurrenceIn(nodes, ASK, "body", at))?.path ?? null;
  assert.deepEqual([found(0), found(1)], ["output", "data.status"]);
  assert.equal(found(2), null, "a path the tree does not list is not a value of it");
  assert.equal(entryOfOccurrence(null, occurrenceIn(nodes, ASK, "body", 0)), null);
});

test("a value that sits below a branch is found, and the ids of the branches above it are given so that the tree can be opened to it", () => {
  const nodes = world({ [ASK]: { body: ref(FETCH, "data.status") } });
  const root = valueRoot(candidatesOf(nodes), FETCH);
  const entry = entryOfOccurrence(root, occurrenceIn(nodes, ASK, "body"));
  assert.equal(entry.path, "data.status");
  assert.deepEqual(openIdsFor(root, entry), [root.children.find((e) => e.label === "data").id]);
  assert.deepEqual(openIdsFor(root, root.children.find((e) => e.label === "output")), [], "a value at the top has nothing above it");
});

test("an occurrence stands for the place that holds it: the whole text of a setting, a field of an Output, a part of a condition", () => {
  const nodes = world();
  const idOf = (reader, key, at = 0) => placeOfOccurrence(placesFor(nodes.get(reader)).places, occurrenceIn(nodes, reader, key, at))?.id;
  assert.equal(idOf(ASK, "body"), "body");
  assert.equal(idOf(OUT, "outputs"), "outputs#first");
  assert.equal(idOf(CHECK, "conditions"), "conditions#items.0.left");
});

test("an occurrence in a setting that is no place (the node offers none there) stands for no place", () => {
  const nodes = world({ [ASK]: { url: "x", method: ref(FETCH, "output") } });
  assert.equal(placeOfOccurrence(placesFor(nodes.get(ASK)).places, occurrenceIn(nodes, ASK, "method")), null);
});

test("a reference of a row of rows stands for its row", () => {
  const nodes = world({ [ASK]: { url: "x" } });
  nodes.get(ASK).kind = "agent";
  nodes.get(ASK).config = { inputs: `tone = formal\ncomments = ${ref(FETCH, "output")}` };
  const places = placesOf(nodes.get(ASK), kinds("agent").settings, { agentInputs: [{ name: "comments" }, { name: "tone" }] }).places;
  assert.equal(placeOfOccurrence(places, occurrenceIn(nodes, ASK, "inputs"))?.id, "inputs#comments");
});

test("another value for the same place replaces the reference where it stands: one patch on the node that holds it", () => {
  const nodes = world();
  const entry = treeEntry(nodes, FETCH, "exit_code");
  const done = plan(nodes, occurrenceIn(nodes, ASK, "body"), { entry, changed: true, targetId: ASK, placeId: "body" });
  assert.equal(done.ready, true);
  assert.equal(done.kind, "replace");
  assert.deepEqual(done.patches, [{ nodeId: ASK, key: "body", before: `Say ${ref(FETCH, "output")} now`, after: `Say ${ref(FETCH, "exit_code")} now` }]);
  assert.deepEqual(done.preview, [{ role: "in", nodeId: ASK, words: "Body", before: `Say \${node:Fetch.output} now`, after: `Say \${node:Fetch.exit_code} now` }]);
});

test("the same value in the same place changes nothing, and says so", () => {
  const nodes = world();
  const occurrence = occurrenceIn(nodes, ASK, "body");
  assert.deepEqual(plan(nodes, occurrence, { targetId: ASK, placeId: "body" }), { ready: false, why: "same" });
  const entry = treeEntry(nodes, FETCH, "output");
  assert.deepEqual(plan(nodes, occurrence, { entry, changed: true, targetId: ASK, placeId: "body" }), { ready: false, why: "same" }, "the value chosen again spells the same reference");
});

test("a move inside one node into a setting that is another key writes the new place first and then clears the old one: two patches", () => {
  const nodes = world();
  const done = plan(nodes, occurrenceIn(nodes, ASK, "body"), { targetId: ASK, placeId: "url" });
  assert.equal(done.kind, "move");
  assert.deepEqual(done.patches, [
    { nodeId: ASK, key: "url", before: "http://example.test/", after: `http://example.test/${ref(FETCH, "output")}` },
    { nodeId: ASK, key: "body", before: `Say ${ref(FETCH, "output")} now`, after: "Say now" },
  ]);
  assert.deepEqual(done.preview.map((p) => [p.role, p.words]), [["into", "URL"], ["out", "Body"]]);
});

test("a move to a place of the same setting is one patch: the text is read after the old reference was taken out", () => {
  const nodes = world();
  const done = plan(nodes, occurrenceIn(nodes, OUT, "outputs"), { targetId: OUT, placeId: "outputs#second" });
  assert.equal(done.kind, "move");
  assert.deepEqual(done.patches.map((p) => [p.nodeId, p.key]), [[OUT, "outputs"]]);
  assert.deepEqual(done.patches[0].after.map((f) => [f.name, f.value]), [["first", ""], ["second", ref(FETCH, "output")]]);
  assert.deepEqual(done.patches[0].before.map((f) => f.value), [ref(FETCH, "output"), ""]);
});

test("a move to another node writes that node first, then the node that held the reference, and what the new place held is kept", () => {
  const nodes = world({ [OTHER]: { url: "http://other.test/", body: "" } });
  const done = plan(nodes, occurrenceIn(nodes, ASK, "body"), { targetId: OTHER, placeId: "url" });
  assert.deepEqual(done.patches, [
    { nodeId: OTHER, key: "url", before: "http://other.test/", after: `http://other.test/${ref(FETCH, "output")}` },
    { nodeId: ASK, key: "body", before: `Say ${ref(FETCH, "output")} now`, after: "Say now" },
  ]);
  assert.deepEqual(done.preview.map((p) => [p.role, p.nodeId, p.before, p.after]), [
    ["into", OTHER, "http://other.test/", "http://other.test/${node:Fetch.output}"],
    ["out", ASK, "Say ${node:Fetch.output} now", "Say now"],
  ]);
  assert.equal(done.appended, true);
});

test("a move can change the value as well: the reference that is written is the one chosen, not the one that stood there", () => {
  const nodes = world();
  const entry = treeEntry(nodes, FETCH, "exit_code");
  const done = plan(nodes, occurrenceIn(nodes, ASK, "body"), { entry, changed: true, targetId: OTHER, placeId: "body" });
  assert.equal(done.patches[0].after, ref(FETCH, "exit_code"));
  assert.equal(done.patches[1].after, "Say now");
});

test("a move keeps the reference as it was written when the value was not changed, whatever the spelling of its node", () => {
  const nodes = world({ [ASK]: { body: "see ${node.Fetch.output} here" } });
  const done = plan(nodes, occurrenceIn(nodes, ASK, "body"), { targetId: OTHER, placeId: "body" });
  assert.equal(done.patches[0].after, "${node.Fetch.output}");
});

test("a move into a new field of an Output makes the field with a name, and takes the reference out of the old place", () => {
  const nodes = world();
  const entry = treeEntry(nodes, FETCH, "output");
  const done = plan(nodes, occurrenceIn(nodes, ASK, "body"), { entry, changed: false, targetId: OUT, placeId: "outputs#+", name: "from_ask" });
  assert.equal(done.ready, true);
  const added = done.patches[0].after.at(-1);
  assert.deepEqual([added.name, added.value, added.description], ["from_ask", ref(FETCH, "output"), "Fetch.output"]);
  assert.equal(done.patches[1].key, "body");
});

test("a name that is taken is refused for a new field, as for a new mapping", () => {
  const nodes = world();
  assert.equal(plan(nodes, occurrenceIn(nodes, ASK, "body"), { targetId: OUT, placeId: "outputs#+", name: "first" }).why, "name_exists");
  assert.equal(plan(nodes, occurrenceIn(nodes, ASK, "body"), { targetId: OUT, placeId: "outputs#+", name: "Bad Name" }).why, "name_invalid");
});

test("a move to a node needs a place: none chosen is said, and a place that takes nothing now gives its reason", () => {
  const nodes = world();
  const occurrence = occurrenceIn(nodes, ASK, "body");
  assert.deepEqual(plan(nodes, occurrence, { targetId: OTHER, placeId: null }), { ready: false, why: "no_place" });
  assert.deepEqual(plan(nodes, occurrence, { targetId: OTHER, placeId: "nothing" }), { ready: false, why: "no_place" });
  const full = world({ [OUT]: { outputs: Array.from({ length: 30 }, (_, at) => field(`f${at}`)) } });
  assert.equal(plan(full, occurrenceIn(full, ASK, "body"), { targetId: OUT, placeId: "outputs#+", name: "more" }).why, "full");
});

test("a move never goes into a text that would be too long for its setting", () => {
  const nodes = world({ [OTHER]: { url: "x".repeat(1999), body: "" } });
  const done = plan(nodes, occurrenceIn(nodes, ASK, "body"), { targetId: OTHER, placeId: "url" });
  assert.equal(done.why, "too_long");
  assert.ok(done.limit > 0 && done.length > done.limit);
});

test("a change of the value in the same place is refused when it would make the text too long", () => {
  const long = `http://x/${"y".repeat(1940)}${ref(FETCH, "output")}`;
  const nodes = world({ [ASK]: { url: long } });
  const entry = treeEntry(nodes, FETCH, "exit_code");
  const done = plan(nodes, occurrenceIn(nodes, ASK, "url"), { entry, changed: true, targetId: ASK, placeId: "url" });
  assert.equal(done.why, "too_long");
  assert.ok(done.length > done.limit);
});

test("when the old place no longer holds the reference nothing is planned: it is stale, for a replacement and for a move", () => {
  const nodes = world();
  const occurrence = occurrenceIn(nodes, ASK, "body");
  nodes.get(ASK).config = { ...nodes.get(ASK).config, body: "somebody typed here" };
  const entry = treeEntry(nodes, FETCH, "exit_code");
  assert.deepEqual(plan(nodes, occurrence, { entry, changed: true, targetId: ASK, placeId: "body" }), { ready: false, why: "stale" });
  assert.deepEqual(plan(nodes, occurrence, { targetId: OTHER, placeId: "body" }), { ready: false, why: "stale" });
  nodes.delete(ASK);
  assert.deepEqual(plan(nodes, occurrence, { targetId: OTHER, placeId: "body" }), { ready: false, why: "stale" });
});

test("a reference in a setting that is no place stays there and its value can be replaced; it cannot be left out of the choice by naming no place", () => {
  const nodes = world({ [ASK]: { method: ref(FETCH, "output") } });
  const occurrence = occurrenceIn(nodes, ASK, "method");
  const entry = treeEntry(nodes, FETCH, "exit_code");
  const done = plan(nodes, occurrence, { entry, changed: true, targetId: ASK, placeId: null });
  assert.equal(done.kind, "replace");
  assert.equal(done.patches[0].after, ref(FETCH, "exit_code"));
  assert.equal(plan(nodes, occurrence, { targetId: ASK, placeId: null }).why, "same");
});

test("a place that takes a file only takes a reference to a file", () => {
  const script = { id: OTHER, kind: "script", name: "Run", config: { input_files: "" } };
  const nodes = world();
  nodes.set(OTHER, script);
  const done = plan(nodes, occurrenceIn(nodes, ASK, "body"), { targetId: OTHER, placeId: "input_files#+" });
  assert.equal(done.why, "not_file");
});

test("in rows of name = value the preview is the row and a move between two rows of the same text is one patch that leaves the other rows alone", () => {
  const nodes = world();
  nodes.get(ASK).kind = "agent";
  nodes.get(ASK).config = { inputs: `tone = formal\ncomments = ${ref(FETCH, "output")}` };
  const agentPlaces = (node) => (node.kind === "agent" ? placesOf(node, kinds("agent").settings, { agentInputs: [{ name: "comments" }, { name: "tone" }] }) : placesFor(node));
  const occurrence = occurrenceIn(nodes, ASK, "inputs");
  const entry = treeEntry(nodes, FETCH, "exit_code");
  const replaced = planEdit({ occurrence, nodes, placesOf: agentPlaces, sourceName: "Fetch", entry, changed: true, targetId: ASK, placeId: "inputs#comments" });
  assert.deepEqual(replaced.preview.map((p) => [p.before, p.after]), [[`comments = \${node:Fetch.output}`, `comments = \${node:Fetch.exit_code}`]]);
  const moved = planEdit({ occurrence, nodes, placesOf: agentPlaces, sourceName: "Fetch", entry: null, changed: false, targetId: ASK, placeId: "inputs#tone" });
  assert.deepEqual(moved.patches.map((p) => [p.key, p.after]), [["inputs", `tone = formal${ref(FETCH, "output")}\ncomments =`]]);
  assert.equal(moved.appended, true, "the row had a value: the reference is appended to it, nothing is overwritten");
});

test("a reference of a setting moved into the input of a guard attached to another node: the guard's place first, with its whole mapping, then the setting is cleared (ADR-177 P7)", () => {
  const nodes = world();
  const guards = [{ id: "a1", guard: "Health", scopeType: "node", inputs: [{ name: "history" }, { name: "rounds" }], input_values: { rounds: "5" } }];
  const placesWith = (node) => placesOf(node, kinds(node.kind).settings, { guards: node.id === OTHER ? guards : [] });
  const occurrence = occurrenceIn(nodes, ASK, "body");
  const result = planEdit({ occurrence, nodes, placesOf: placesWith, sourceName: "Fetch", entry: null, changed: false, targetId: OTHER, placeId: "guard:a1#history" });
  assert.equal(result.ready, true);
  assert.deepEqual(result.patches, [
    { nodeId: OTHER, key: "guard:a1", before: { rounds: "5" }, after: { rounds: "5", history: ref(FETCH, "output") } },
    { nodeId: ASK, key: "body", before: `Say ${ref(FETCH, "output")} now`, after: "Say now" },
  ]);
  assert.equal(result.preview[0].words, "Guard “Health”: input history");
});
