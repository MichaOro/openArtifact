/* What the server's check says of the references of a graph, as the Mapping tab uses it (editor/mapping-server-model.js, ADR-164): which findings are kept, and when a verdict is out of date. */
import assert from "node:assert/strict";
import { test } from "node:test";

const { recordOf, snapshotOf, verdictsFrom } = await import("../../openartifact/static/js/editor/mapping-server-model.js");

const ID = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const FETCH = ID(1);
const READER = ID(2);
const ref = (id, tail) => `\${node:${id}.${tail}}`;
const node = (id, name, kind, config = {}) => ({ id, name, kind, config });
const nodes = (url = `http://x/${ref(ID(9), "output")}`) => [node(FETCH, "Fetch", "http", { url: "http://x" }), node(READER, "Reader", "http", { url })];
const finding = (code, text, reader = READER, about = "data") => ({ level: "error", code, node_id: reader, node_name: "Reader", message: "m", reference: { key: "url", text, source_id: null, about } });

test("a finding about a reference is a verdict for that reference, by the node that holds it and its text", () => {
  const graph = nodes();
  const text = ref(ID(9), "output");
  const said = verdictsFrom(recordOf(snapshotOf(graph), [finding("node_missing", text)]), graph);
  assert.deepEqual(said(READER, text), { code: "node_missing" });
  assert.equal(said(READER, "${node:other.output}"), undefined, "a reference the check does not mention");
  assert.equal(said(FETCH, text), undefined, "the same text in another node");
});

test("findings about the flow, findings that are about no reference and codes the tab has no words for are left out", () => {
  const graph = nodes();
  const text = ref(FETCH, "output");
  const findings = [
    finding("node_not_before", text, READER, "flow"),
    finding("node_elsewhere", "${(Else).output}", READER, "flow"),
    { level: "error", code: "list_source_empty", node_id: READER, node_name: "Reader", message: "m", reference: null },
    { level: "error", code: "card_field_missing", node_id: READER, node_name: "Reader", message: "m" },
    finding("card_field_missing", "${card.x}"),
    finding("file_not_handed", ref(FETCH, "file:a.md")),
  ];
  const record = recordOf(snapshotOf(graph), findings);
  assert.equal(record.said.size, 0);
});

test("a reference with more than one finding keeps the one that says the node is not there", () => {
  const graph = nodes();
  const text = ref(FETCH, "data.x.length");
  const said = verdictsFrom(recordOf(snapshotOf(graph), [finding("not_a_list", text), finding("node_missing", text)]), graph);
  assert.equal(said(READER, text).code, "node_missing");
  const other = verdictsFrom(recordOf(snapshotOf(graph), [finding("node_no_result", text), finding("not_a_list", text)]), graph);
  assert.equal(other(READER, text).code, "node_no_result");
});

test("a verdict is dropped when the setting that holds the reference changed since the check was asked", () => {
  const graph = nodes();
  const text = ref(ID(9), "output");
  const record = recordOf(snapshotOf(graph), [finding("node_missing", text)]);
  assert.ok(verdictsFrom(record, graph)(READER, text), "as it was");
  const fixed = nodes("http://x/fixed");
  assert.equal(verdictsFrom(record, fixed)(READER, text), undefined, "the line was fixed after the question");
  const other = nodes();
  other[0].config = { url: "http://changed" };
  assert.ok(verdictsFrom(record, other)(READER, text), "a setting of another node does not matter");
});

test("a verdict is dropped when the nodes of the graph are not the ones it was made for: one came, went, was renamed, or an answer format changed", () => {
  const text = "${(Late).output}";
  const graph = nodes(`http://x/${text}`);
  const record = recordOf(snapshotOf(graph), [finding("node_missing", text)]);
  assert.ok(verdictsFrom(record, graph)(READER, text));
  assert.equal(verdictsFrom(record, [...graph, node(ID(3), "Late", "http")])(READER, text), undefined, "a node with that name came");
  assert.equal(verdictsFrom(record, graph.filter((n) => n.id !== FETCH))(READER, text), undefined, "a node went");
  assert.equal(verdictsFrom(record, graph.map((n) => (n.id === FETCH ? { ...n, name: "Late" } : n)))(READER, text), undefined, "a node was renamed");
  const agent = (format) => [node(ID(4), "Agent", "agent", { answer_format: format }), node(READER, "Reader", "http", { url: `http://x/${text}` })];
  const asked = recordOf(snapshotOf(agent([{ name: "a", type: "list" }])), [finding("not_a_list", text)]);
  assert.equal(verdictsFrom(asked, agent([{ name: "b", type: "list" }]))(READER, text), undefined, "an answer format changed");
});

test("the order of the keys of a setting, a mock and the position of a node change nothing", () => {
  const first = [node(READER, "Reader", "http", { url: "u", body: "b", _mock: { enabled: false } })];
  const second = [{ ...node(READER, "Reader", "http", { body: "b", url: "u", _mock: { enabled: true } }), x: 5 }];
  assert.equal(snapshotOf(first).signature, snapshotOf(second).signature);
  const record = recordOf(snapshotOf(first), [finding("node_missing", "${(A).output}")]);
  assert.ok(verdictsFrom(record, second)(READER, "${(A).output}"));
});

test("no answer yet, or an answer with nothing to say, is no verdict", () => {
  assert.equal(verdictsFrom(null, nodes())(READER, "x"), undefined);
  assert.equal(verdictsFrom(recordOf(snapshotOf(nodes()), undefined), nodes())(READER, "x"), undefined);
  assert.equal(snapshotOf(new Map(nodes().map((n) => [n.id, n]))).signature, snapshotOf(nodes()).signature, "a Map of nodes reads as a list");
});

test("the two codes of a placement are kept: an output the action does not declare and an action with no contract", () => {
  const graph = nodes();
  const [missing, none] = [ref(FETCH, "data.x"), ref(FETCH, "data.y")];
  const said = verdictsFrom(recordOf(snapshotOf(graph), [finding("output_missing", missing), finding("placement_no_contract", none)]), graph);
  assert.deepEqual(said(READER, missing), { code: "output_missing" });
  assert.deepEqual(said(READER, none), { code: "placement_no_contract" });
});

test("a reference with a code of a placement and one that names no node keeps the one that names no node", () => {
  const graph = nodes();
  const text = ref(FETCH, "data.x");
  for (const code of ["output_missing", "placement_no_contract"]) {
    const said = verdictsFrom(recordOf(snapshotOf(graph), [finding(code, text), finding("node_missing", text)]), graph);
    assert.equal(said(READER, text).code, "node_missing", code);
  }
  const both = verdictsFrom(recordOf(snapshotOf(graph), [finding("output_missing", text), finding("node_no_result", text)]), graph);
  assert.equal(both(READER, text).code, "node_no_result", "what the node leaves comes before what an action declares");
});

test("a change of what the place of a guard maps is a reason to ask again; its references are judged by the watched node and the text (ADR-177 P7)", () => {
  const graph = nodes(`http://x`);
  const text = ref(ID(9), "output");
  const place = (values) => [{ id: "a1", reader: READER, guard: "Health", input_values: values }];
  assert.notEqual(snapshotOf(graph, place({ history: text })).signature, snapshotOf(graph, place({ history: "plain" })).signature);
  assert.equal(snapshotOf(graph, []).signature, snapshotOf(graph).signature, "no guards: the signature of before");
  const guardFinding = { ...finding("node_missing", text), reference: { key: "guard:a1", text, source_id: null, about: "data" } };
  const said = verdictsFrom(recordOf(snapshotOf(graph, place({ history: text })), [guardFinding]), graph);
  assert.deepEqual(said(READER, text), { code: "node_missing" });
});
