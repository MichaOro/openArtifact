import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { mappingOf, referencesOf } from "../../openartifact/static/js/editor/mapping-lines-model.js";

// The lines of the Mapping tab are derived from the references in the settings of the nodes (editor/mapping-lines-model.js). The grammar of a reference is the
// server's (engine/context.py): the same cases as tests/test_reference_grammar_mirror.py, from one file.
const FIXTURE = JSON.parse(readFileSync(new URL("./fixtures/reference-grammar.json", import.meta.url), "utf8"));
const ID = (n) => `00000000-0000-4000-8000-00000000000${n}`;
const BODY = ID(1);
const AGENT = ID(2);
const CODE = ID(3);
const ALONE = ID(4);

const node = (id, name, config = {}, kind = "code") => ({ id, kind, name, config });
const graph = (...nodes) => nodes;

for (const spec of FIXTURE.cases) {
  test(`the grammar: ${spec.name}`, () => {
    const found = referencesOf(spec.text).map(({ shown, ref }) => ({
      shown,
      ref: ref && { kind: ref.kind, name: ref.name, field: ref.field, path: ref.path, node_id: ref.nodeId, file: ref.file },
    }));
    assert.deepEqual(found, spec.refs);
  });
}

test("a reference in a field is a line from the node it names to the node that holds it, labelled with the last segment", () => {
  const { lines } = mappingOf(graph(node(BODY, "Body"), node(AGENT, "Agent", { prompt: `Use \${node:${BODY}.data.x}` })));
  assert.equal(lines.length, 1);
  assert.deepEqual({ from: lines[0].from, to: lines[0].to, label: lines[0].label }, { from: BODY, to: AGENT, label: "x" });
  assert.deepEqual(lines[0].references, [`\${node:${BODY}.data.x}`]);
});

test("the label is the field when there is no path, the last step of a deep path, and the file name of a file", () => {
  const label = (reference) => mappingOf(graph(node(BODY, "Body"), node(AGENT, "Agent", { text: reference }))).lines[0].label;
  assert.equal(label(`\${node:${BODY}.output}`), "output");
  assert.equal(label(`\${node:${BODY}.data.usage.total_tokens}`), "total_tokens");
  assert.equal(label(`\${node:${BODY}.file:report.md}`), "report.md");
  assert.equal(label(`\${node:${BODY}.file:out/report.md}`), "report.md");
});

test("several references of the same pair make one line with the segments listed, and the tooltip has them all", () => {
  const { lines } = mappingOf(
    graph(node(BODY, "Body"), node(AGENT, "Agent", { prompt: `\${node:${BODY}.data.x}`, inputs: { a: `\${node:${BODY}.data.y}`, b: [`\${node:${BODY}.data.x}`] } })),
  );
  assert.equal(lines.length, 1);
  assert.equal(lines[0].label, "x, y");
  assert.deepEqual(lines[0].references, [`\${node:${BODY}.data.x}`, `\${node:${BODY}.data.y}`]);
});

test("a long list of segments is shortened in the label and complete in the references", () => {
  const names = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot"];
  const text = names.map((n) => `\${node:${BODY}.data.${n}}`).join(" ");
  const [line] = mappingOf(graph(node(BODY, "Body"), node(AGENT, "Agent", { text }))).lines;
  assert.ok(line.label.length <= 24, line.label);
  assert.match(line.label, /^alpha, bravo, \+4$/);
  assert.equal(line.references.length, 6);
});

test("the pair is told by direction: two nodes that address each other have two lines", () => {
  const { lines } = mappingOf(
    graph(node(BODY, "Body", { text: `\${node:${AGENT}.output}` }), node(AGENT, "Agent", { text: `\${node:${BODY}.output}` })),
  );
  assert.deepEqual(lines.map((l) => [l.from, l.to]).sort(), [[AGENT, BODY], [BODY, AGENT]].sort());
});

test("a reference in a text deep inside a setting counts (an agent's inputs, Edit Fields rows, a condition tree)", () => {
  const inputs = `who = \${node:${BODY}.data.name}\nsize = 3`;
  const tree = { all: [{ left: `\${node:${AGENT}.outcome}`, op: "eq", right: "pass" }] };
  const { lines } = mappingOf(graph(node(BODY, "Body"), node(AGENT, "Agent", { inputs }, "agent"), node(CODE, "If", { conditions: tree }, "if")));
  assert.deepEqual(lines.map((l) => `${l.from}>${l.to}:${l.label}`).sort(), [`${AGENT}>${CODE}:outcome`, `${BODY}>${AGENT}:name`].sort());
});

test("a reference to a node that is not in the graph makes no line and connects nothing", () => {
  const { lines, connected } = mappingOf(graph(node(AGENT, "Agent", { text: `\${node:${ID(9)}.output}` })));
  assert.deepEqual(lines, []);
  assert.equal(connected.size, 0);
});

test("a node that refers to itself makes no line and is not connected by it", () => {
  const { lines, connected } = mappingOf(graph(node(AGENT, "Agent", { text: `\${node:${AGENT}.output}` })));
  assert.deepEqual(lines, []);
  assert.equal(connected.size, 0);
});

test("card, input, now, loop and var have no node as source: no line, and nothing is connected by them", () => {
  const text = "${card.title} ${input.who} ${now} ${loop.item.name} ${var.total} ${secret:KEY}";
  const { lines, connected } = mappingOf(graph(node(BODY, "Body"), node(AGENT, "Agent", { text })));
  assert.deepEqual(lines, []);
  assert.equal(connected.size, 0);
});

test("a node is connected when it addresses another node or another node addresses it; one without a mapping is not", () => {
  const { connected, partners } = mappingOf(
    graph(node(BODY, "Body"), node(AGENT, "Agent", { text: `\${node:${BODY}.output}` }), node(ALONE, "Alone", { text: "${card.title}" })),
  );
  assert.deepEqual([...connected].sort(), [AGENT, BODY].sort());
  assert.equal(connected.has(ALONE), false);
  assert.deepEqual(partners.get(AGENT), [BODY]);
  assert.deepEqual(partners.get(BODY), [AGENT]);
});

test("a node by the key of its name or by its name in brackets is found when one node has the key; two nodes with it are ambiguous and make no line", () => {
  const one = mappingOf(graph(node(BODY, "Get comments"), node(AGENT, "Agent", { text: "${(Get comments).output} ${node.Get_comments.data.n}" }))).lines;
  assert.equal(one.length, 1);
  assert.deepEqual(one[0].references, ["${(Get comments).output}", "${node.Get_comments.data.n}"]);
  const two = mappingOf(graph(node(BODY, "Body"), node(CODE, "Body"), node(AGENT, "Agent", { text: "${(Body).output}" })));
  assert.deepEqual(two.lines, []);
});

test("a malformed reference and a reference in the readable form of the editor are no line (the check reports them)", () => {
  const { lines } = mappingOf(graph(node(BODY, "Body"), node(AGENT, "Agent", { text: `\${node:Body.output} \${node:${BODY}.bogus} \${node:${BODY}.output.x}` })));
  assert.deepEqual(lines, []);
});

test("the nodes can come as a Map (the canvas holds one) and a node without settings is fine", () => {
  const map = new Map([[BODY, node(BODY, "Body", undefined)], [AGENT, { id: AGENT, kind: "agent", name: "Agent", config: null }]]);
  assert.deepEqual(mappingOf(map).lines, []);
});
