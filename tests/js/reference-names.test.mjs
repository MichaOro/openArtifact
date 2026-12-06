/* What a field shows of a reference (editor/reference-names.js, ADR-082 addendum 1): stored text has `${node:<uuid>.field}`, the user reads and
 * writes `${node:<name>.field}`; two pure conversions that never resolve anything. */
import assert from "node:assert/strict";
import { test } from "node:test";

const { ReferenceNames, labelsFor } = await import("../../openartifact/static/js/editor/reference-names.js");

const A = "11111111-1111-4111-8111-111111111111";
const B = "22222222-2222-4222-8222-222222222222";
const C = "33333333-3333-4333-8333-333333333333";
const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/;

const nodes = [
  { id: A, name: "Fetch user" },
  { id: B, name: "Test", definition_name: "Test: Code und HTTP", placement_number: 4 },
];
const names = () => new ReferenceNames(() => nodes);

test("an id is shown as the name of its node, a placement with its number, and no uuid is left in the text", () => {
  const shown = names().display(`a \${node:${A}.data.id} and \${node:${B}.success}`);
  assert.equal(shown, "a ${node:Fetch user.data.id} and ${node:Test: Code und HTTP #4.success}");
  assert.doesNotMatch(shown, UUID);
});

test("the way back gives the stored text again (a round trip), also for a reference that is still being typed", () => {
  const stored = `x \${node:${A}.output} y \${node:${B}.data.greeting}`;
  const converter = names();
  assert.equal(converter.stored(converter.display(stored)), stored);
  assert.equal(converter.display(`\${node:${A}.`), "${node:Fetch user.");
  assert.equal(converter.stored("${node:Fetch user."), `\${node:${A}.`);
});

test("a rename changes what is shown and not what is stored", () => {
  const stored = `\${node:${A}.output}`;
  const renamed = [{ id: A, name: "Download" }, nodes[1]];
  const converter = new ReferenceNames(() => renamed);
  assert.equal(converter.display(stored), "${node:Download.output}");
  assert.equal(converter.stored("${node:Download.output}"), stored);
});

test("names that two nodes share carry the server's #1 and #2 (the marker of actions); the bare shared name names neither and stays as typed", () => {
  const twice = [{ id: A, kind: "code", name: "Same", placement_number: 1 }, { id: B, kind: "artifact", name: "Same", placement_number: 2 }];
  assert.deepEqual([...labelsFor(twice).values()], ["Same #1", "Same #2"]);
  const converter = new ReferenceNames(() => twice);
  assert.equal(converter.display(`\${node:${B}.output}`), "${node:Same #2.output}");
  assert.equal(converter.stored("${node:Same #2.output}"), `\${node:${B}.output}`);
  assert.equal(converter.stored("${node:Same.output}"), "${node:Same.output}", "ambiguous: left alone, the check before publishing reports it");
  assert.equal(converter.stored("${node:Same (2).output}"), "${node:Same (2).output}", "the old (n) form is no longer a name: left as typed for the check to report");
});

test("a unique name has no marker, and a shared name the server has not numbered yet gets #n in the order of the nodes", () => {
  assert.deepEqual([...labelsFor([{ id: A, name: "Alone" }, { id: B, name: "Other" }]).values()], ["Alone", "Other"]);
  assert.deepEqual([...labelsFor([{ id: A, name: "Same" }, { id: B, name: "Same" }]).values()], ["Same #1", "Same #2"]);
});

test("an id that no node has any more is shown as (deleted node) and is NOT destroyed by a save", () => {
  const converter = names();
  const shown = converter.display(`\${node:${C}.output} then \${node:${A}.output}`);
  assert.equal(shown, "${node:(deleted node).output} then ${node:Fetch user.output}");
  assert.equal(converter.stored(shown), `\${node:${C}.output} then \${node:${A}.output}`, "the deleted node's own id goes back");
  const D = "44444444-4444-4444-8444-444444444444";
  const two = converter.display(`\${node:${C}.x} \${node:${D}.y}`);
  assert.equal(two, "${node:(deleted node).x} ${node:(deleted node 2).y}");
  assert.equal(converter.stored(two), `\${node:${C}.x} \${node:${D}.y}`);
});

test("a readable form that names no node is left as written, the old name form and other references are not touched", () => {
  const converter = names();
  assert.equal(converter.stored("${node:Nobody.output}"), "${node:Nobody.output}");
  const plain = "${(Fetch user).output} ${card.title} ${var.x} ${secret:KEY} and text";
  assert.equal(converter.display(plain), plain);
  assert.equal(converter.stored(plain), plain);
  assert.equal(converter.stored(`\${node:${A}.output}`), `\${node:${A}.output}`, "an id already: nothing to do");
});

test("the longest name wins when one name begins with another, and a character that would end a reference is cleaned", () => {
  const several = [{ id: A, name: "A" }, { id: B, name: "A.B" }, { id: C, name: "Odd} name" }];
  const converter = new ReferenceNames(() => several);
  assert.equal(converter.stored("${node:A.B.output}"), `\${node:${B}.output}`);
  assert.equal(converter.stored("${node:A.output}"), `\${node:${A}.output}`);
  assert.equal(converter.display(`\${node:${C}.output}`), "${node:Odd name.output}");
});

// ── the short texts (ADR-082 addendum 3) ────────────────────────────

const { displayText, displayConfig } = await import("../../openartifact/static/js/editor/reference-names.js");

test("displayText takes a list or a Map of nodes, keeps the path after the name and leaves a text without references alone", () => {
  assert.equal(displayText(`\${node:${A}.data.x} is empty`, nodes), "${node:Fetch user.data.x} is empty");
  assert.equal(displayText(`\${node:${A}.output}`, new Map(nodes.map((n) => [n.id, n]))), "${node:Fetch user.output}");
  assert.equal(displayText("plain text", nodes), "plain text");
  assert.equal(displayText(null, nodes), "");
});

test("a node that does not exist any more is shown as (deleted node), never as its id", () => {
  const shown = displayText(`\${node:${C}.output}`, nodes);
  assert.match(shown, /\(deleted node\)/);
  assert.doesNotMatch(shown, UUID);
});

test("displayConfig changes the texts of a config and nothing else", () => {
  const config = { left_1: `\${node:${A}.output}`, operator_1: "is empty", n: 3, flag: true, nested: { a: `\${node:${A}.x}` } };
  const shown = displayConfig(config, nodes);
  assert.equal(shown.left_1, "${node:Fetch user.output}");
  assert.equal(shown.operator_1, "is empty");
  assert.equal(shown.n, 3);
  assert.equal(shown.flag, true);
  // the texts inside an object or a list are shown by names too (card #450: the conditions of an If node are a tree, and its caption reads them)
  assert.deepEqual(shown.nested, { a: "${node:Fetch user.x}" });
  assert.equal(config.nested.a, `\${node:${A}.x}`, "the config itself is not changed");
  assert.deepEqual(displayConfig({ list: [`\${node:${A}.x}`, 4, null] }, nodes).list, ["${node:Fetch user.x}", 4, null]);
  assert.equal(displayConfig(undefined, nodes), undefined);
});

test("the line under an If node names the node, not its id (the caption is made from the shown config)", async () => {
  const { FUNCTIONS } = await import("../../openartifact/static/js/editor/view-functions.js");
  const tree = { type: "group", mode: "all", items: [{ type: "condition", value_type: "string", operator: "is not empty", left: `\${node:${A}.output}`, right: "" }] };
  const node = { id: "if", name: "If", config: { conditions: tree } };
  const line = FUNCTIONS.caption.if_summary({ ...node, config: displayConfig(node.config, nodes) }, {});
  assert.equal(line, "${node:Fetch user.output} is not empty");
  assert.doesNotMatch(line, UUID);
  const raw = FUNCTIONS.caption.if_summary(node, {});
  assert.match(raw, /11111111-1111/); // without the conversion the id is what the old line showed (cut at 40 characters)
});

// ── one rule on both sides: the cases the server's conversion (graph/readable_references.py) is held to too ──

const { readFileSync } = await import("node:fs");
const FIXTURE = JSON.parse(readFileSync(new URL("./fixtures/readable-references.json", import.meta.url), "utf8"));

for (const spec of FIXTURE.cases) {
  test(`the names and the conversion are the server's: ${spec.name}`, () => {
    assert.deepEqual(Object.fromEntries(labelsFor(spec.nodes)), spec.labels);
    const converter = new ReferenceNames(() => spec.nodes);
    for (const [shown, stored] of spec.texts) assert.equal(converter.stored(shown), stored, shown);
  });
}

// ── a text at any depth of a list or an object (the tree of an If node, the rows of a list of changes) ──

test("storedValue and displayValue convert every text at any depth and leave the shape and the other values alone", () => {
  const converter = names();
  const shown = { type: "group", items: [{ left: "${node:Fetch user.output}", right: 5, flag: true }, { items: ["${node:Fetch user.data.id}", null] }], note: "plain" };
  const stored = { type: "group", items: [{ left: `\${node:${A}.output}`, right: 5, flag: true }, { items: [`\${node:${A}.data.id}`, null] }], note: "plain" };
  assert.deepEqual(converter.storedValue(shown), stored);
  assert.deepEqual(converter.displayValue(stored), shown);
  assert.deepEqual(converter.storedValue(converter.displayValue(stored)), stored, "a round trip");
  assert.equal(converter.storedValue(7), 7);
  assert.equal(converter.storedValue(null), null);
  assert.equal(converter.displayValue(undefined), undefined);
  assert.equal(shown.items[0].left, "${node:Fetch user.output}", "the value given is not changed");
});

test("a deleted node inside a tree goes back to its own id on the way out, through the same converter", () => {
  const converter = names();
  const shown = converter.displayValue({ items: [{ left: `\${node:${C}.output}` }] });
  assert.equal(shown.items[0].left, "${node:(deleted node).output}");
  assert.deepEqual(converter.storedValue(shown), { items: [{ left: `\${node:${C}.output}` }] });
});
