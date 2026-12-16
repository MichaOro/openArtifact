/* The states of a mapping (editor/mapping-validity-model.js): what a reference of the graph says of itself from the data the editor already has, with no DOM.
 * The kinds are the real descriptions the server gives (tests/fixtures/node-types.json), the nodes the shapes the live configs have. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const JS = "../../openartifact/static/js/editor/";
const { mappingOf } = await import(`${JS}mapping-lines-model.js`);
const { brokenOf, typeConflictOf, validityOf } = await import(`${JS}mapping-validity-model.js`);

const DESCRIBED = new Map(JSON.parse(readFileSync(new URL("../fixtures/node-types.json", import.meta.url), "utf8")).map((d) => [d.kind, d]));
const kinds = (kind) => DESCRIBED.get(kind);

const ID = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const FETCH = ID(1);
const AGENT = ID(2);
const SCRIPT = ID(3);
const TRIGGER = ID(4);
const READER = ID(5);
const OUTPUT = ID(6);
const WORKBENCH = ID(7);
const GONE = ID(9);

const node = (id, name, kind, config = {}) => ({ id, name, kind, config });
const ref = (id, tail) => `\${node:${id}.${tail}}`;

/** A graph with a node of the kinds the cases need; `reader` holds `config`. */
function graph(readerConfig, extra = [], readerKind = "http") {
  return [
    node(TRIGGER, "Trigger", "trigger"),
    node(FETCH, "Fetch", "http", { url: "http://example.test/" }),
    node(AGENT, "Agent", "agent", { agent_id: "a1" }),
    node(SCRIPT, "Script", "script", { code: "print(1)" }),
    node(WORKBENCH, "Bench", "workbench", { operation: "Read", file_name: "a.md" }),
    node(READER, "Reader", readerKind, readerConfig),
    ...extra,
  ];
}

const facts = (extra = {}) => ({ kinds, format: () => null, listed: () => false, valueType: () => undefined, ...extra });
const judge = (nodes, more) => validityOf(nodes, mappingOf(nodes), facts(more));
/** The verdict of the one reference of the one line. */
const only = (verdicts) => {
  assert.equal(verdicts.lines.size, 1, "one line");
  const [line] = [...verdicts.lines.values()];
  assert.equal(line.verdicts.length, 1, "one reference");
  return { state: line.state, ...line.verdicts[0] };
};

// ── a reference whose node is not there: marked at the node that holds it ──

test("a reference to a node that is not in the graph is broken at the node that holds it, with the code the check uses", () => {
  const nodes = graph({ url: `http://x/${ref(GONE, "output")}`, body: "plain" });
  const [found, ...rest] = brokenOf(nodes, { kinds });
  assert.equal(rest.length, 0);
  assert.deepEqual({ reader: found.reader, key: found.key, code: found.code, shown: found.shown }, { reader: READER, key: "url", code: "node_missing", shown: ref(GONE, "output") });
  assert.deepEqual(found.path, []);
  assert.equal(found.index, "http://x/".length);
  assert.deepEqual(found.span, [found.index, found.index + found.shown.length]);
  assert.equal(mappingOf(nodes).lines.length, 0, "no line is possible: there is no source to start from");
});

test("the place of a broken reference is the one of a reference in an Output field: the setting, the row and the field", () => {
  const nodes = graph({}, [node(OUTPUT, "Output", "output", { outputs: [{ name: "a", type: "text", value: "" }, { name: "b", type: "text", value: ref(GONE, "data.x") }] })]);
  const [found] = brokenOf(nodes, { kinds });
  assert.deepEqual({ reader: found.reader, key: found.key, path: found.path, code: found.code }, { reader: OUTPUT, key: "outputs", path: [1, "value"], code: "node_missing" });
});

test("a node that is there makes no broken reference, a reference of a node to itself neither, and the sources that are no node are never judged", () => {
  const nodes = graph({ url: `${ref(FETCH, "output")} ${ref(READER, "output")} \${card.title} \${input.who} \${var.x} \${now} \${loop.item}` });
  assert.deepEqual(brokenOf(nodes, { kinds }), []);
});

test("the readable form of a name that names no node is broken as an unknown node, and one that names two nodes says so", () => {
  const nodes = graph({ url: "${node:Missing.output} ${node:Twin.output}" }, [node(ID(10), "Twin", "http"), node(ID(11), "Twin", "http")]);
  const found = brokenOf(nodes, { kinds });
  assert.deepEqual(found.map((b) => [b.code, b.name, b.shared]), [["reference_unknown_node", "Missing", false], ["reference_unknown_node", "Twin", true]]);
});

test("the readable form of a name that one node has is not judged (the save converts it to the id)", () => {
  assert.deepEqual(brokenOf(graph({ url: "${node:Fetch.output}" }), { kinds }), []);
});

test("a name two nodes that leave a result have is ambiguous; a name no node has is not judged (it may be a node of another action)", () => {
  const twin = [node(ID(10), "Twin", "http"), node(ID(11), "Twin", "http")];
  const found = brokenOf(graph({ url: "${node.Twin.output} ${(Twin).output}" }, twin), { kinds });
  assert.deepEqual(found.map((b) => [b.code, b.name]), [["name_ambiguous", "Twin"], ["name_ambiguous", "Twin"]]);
  assert.deepEqual(brokenOf(graph({ url: "${node.Elsewhere.output} ${(Elsewhere).output}" }), { kinds }), []);
});

test("a name that a trigger and a node share is not ambiguous: the engine counts only the nodes that leave a result", () => {
  const nodes = graph({ url: "${node.Fetch.output}" }, [node(ID(10), "Fetch", "trigger")]);
  assert.deepEqual(brokenOf(nodes, { kinds }), []);
});

test("a malformed reference that names a node is broken as malformed; one that names no node is not the business of the Mapping tab", () => {
  const nodes = graph({ url: `${ref(FETCH, "nothing")} \${node.Fetch.output.x} \${card.Bad} \${loop.item.x.y} \${var.x.y.z}` });
  const found = brokenOf(nodes, { kinds });
  assert.deepEqual(found.map((b) => b.code), ["reference_malformed", "reference_malformed"]);
});

test("the draft's mock and cases, and the texts that are run as written (code, query), hold no reference the engine reads", () => {
  const nodes = graph({ _mock: { reason: ref(GONE, "output") }, code: ref(GONE, "output"), query: ref(GONE, "output") });
  assert.deepEqual(brokenOf(nodes, { kinds }), []);
});

test("a broken reference is listed for the node that holds it, once for each place, in the order of the texts", () => {
  const nodes = graph({ url: ref(GONE, "output"), body: `${ref(GONE, "data.a")} and ${ref(GONE, "data.b")}` });
  const verdicts = judge(nodes);
  assert.deepEqual(verdicts.broken.map((b) => [b.key, b.shown]), [["url", ref(GONE, "output")], ["body", ref(GONE, "data.a")], ["body", ref(GONE, "data.b")]]);
  assert.deepEqual([...verdicts.brokenBy.keys()], [READER]);
  assert.equal(verdicts.brokenBy.get(READER).length, 3);
});

// ── a node that is there, a path that no longer fits ───────────────────

test("a reference to a node that leaves no result is unfit", () => {
  const found = only(judge(graph({ url: ref(TRIGGER, "output") })));
  assert.deepEqual({ state: found.state, code: found.code }, { state: "unfit", code: "node_no_result" });
});

test("a reference to a tool node of a kind that leaves no result is unfit too, the manifest says it", () => {
  const nodes = graph({ url: ref(ID(10), "output") }, [node(ID(10), "Tool", "http_tool")]);
  assert.equal(only(judge(nodes)).code, "node_no_result");
});

test("a file of a node that returns only the files it names: the others are unfit, with the names it has", () => {
  const ok = only(judge(graph({ url: ref(AGENT, "file:output.md") })));
  assert.equal(ok.state, "ok");
  const bad = only(judge(graph({ url: ref(AGENT, "file:report.md") })));
  assert.deepEqual({ state: bad.state, code: bad.code, files: bad.files }, { state: "unfit", code: "node_no_files", files: ["output.md", "system_prompt.md", "user_prompt.md"] });
});

test("a file of a kind that cannot return files is unfit; a Code node's files and a Workbench's are not judged", () => {
  const none = only(judge(graph({ url: ref(FETCH, "file:out.txt") })));
  assert.deepEqual({ state: none.state, code: none.code, files: none.files }, { state: "unfit", code: "node_no_files", files: [] });
  assert.equal(only(judge(graph({ url: ref(SCRIPT, "file:out.txt") }))).state, "unchecked");
  assert.equal(only(judge(graph({ url: ref(WORKBENCH, "file:a.md") }))).state, "unchecked");
});

test("a list that is read as one (data.NAME.length) must be one: the lists of a kind, the lists of an answer format; a Code node's data is free", () => {
  const sizeOfStatus = only(judge(graph({ url: ref(FETCH, "data.status.length") })));
  assert.deepEqual({ state: sizeOfStatus.state, code: sizeOfStatus.code, field: sizeOfStatus.field }, { state: "unfit", code: "not_a_list", field: "status" });
  const format = [{ name: "items", type: "list" }, { name: "verdict", type: "text" }];
  const more = { format: (n) => (n.id === AGENT ? format : null) };
  assert.equal(only(judge(graph({ url: ref(AGENT, "data.items.length") }), [], "http")).state, "unchecked", "without the format nothing is said");
  assert.equal(only(judge(graph({ url: ref(AGENT, "data.items.length") }), more)).state, "ok");
  assert.deepEqual(only(judge(graph({ url: ref(AGENT, "data.verdict.length") }), more)).code, "not_a_list");
  assert.equal(only(judge(graph({ url: ref(SCRIPT, "data.rows.length") }))).state, "unchecked");
});

test("an answer format that no longer has the field makes the line unfit; the data every agent has, and the fields it has, are fine", () => {
  const more = { format: (n) => (n.id === AGENT ? [{ name: "verdict", type: "text" }] : null) };
  const gone = only(judge(graph({ url: ref(AGENT, "data.removed") }), more));
  assert.deepEqual({ state: gone.state, code: gone.code, field: gone.field, fields: gone.fields }, { state: "unfit", code: "data_field_missing", field: "removed", fields: ["verdict"] });
  assert.equal(only(judge(graph({ url: ref(AGENT, "data.removed.deeper") }), more)).state, "unfit");
  for (const own of ["verdict", "model", "usage.total_tokens", "iterations", "limit_reached", "tools", "files", "attempts", "status"]) {
    assert.equal(only(judge(graph({ url: ref(AGENT, `data.${own}`) }), more)).state, "ok", own);
  }
  assert.equal(only(judge(graph({ url: ref(AGENT, "output") }), more)).state, "ok", "the answer's text is always there");
});

test("an agent with a format that is empty has no field of its own; one whose format is not known (not read yet, or unreadable) is never judged", () => {
  const empty = { format: (n) => (n.id === AGENT ? [] : null) };
  assert.equal(only(judge(graph({ url: ref(AGENT, "data.verdict") }), empty)).code, "data_field_missing");
  assert.equal(only(judge(graph({ url: ref(AGENT, "data.verdict") }))).state, "unchecked");
});

test("the data of a kind that leaves free data is never judged: a Code node's, a request's keys the manifest does not list", () => {
  assert.equal(only(judge(graph({ url: ref(SCRIPT, "data.anything.at.all") }))).state, "unchecked");
  assert.equal(only(judge(graph({ url: ref(FETCH, "data.json.name") }))).state, "unchecked");
  assert.equal(only(judge(graph({ url: ref(FETCH, "data.status") }), { listed: (id, path) => id === FETCH && path === "data.status" })).state, "ok");
});

test("a fixed field is never judged: every node that ran has all of them", () => {
  for (const field of ["output", "exit_code", "outcome", "success", "reason", "error_kind", "attempts", "duration_ms"]) {
    assert.equal(only(judge(graph({ url: ref(FETCH, field) }))).state, "ok", field);
  }
});

test("the flow is none of the Mapping tab's business: a node that comes later, or in another branch, is a valid mapping", () => {
  const nodes = graph({ url: ref(FETCH, "output") });
  const verdicts = judge(nodes);
  assert.equal(only(verdicts).state, "ok");
  assert.ok(![...verdicts.lines.values()].some((line) => line.verdicts.some((v) => /node_not_before|loop_/.test(v.code ?? ""))));
});

test("a line takes the worst of its references and says which of them it is", () => {
  const nodes = graph({ url: ref(FETCH, "output"), body: `${ref(FETCH, "file:x.txt")} ${ref(FETCH, "data.status")}` });
  const [line] = [...judge(nodes).lines.values()];
  assert.equal(line.state, "unfit");
  assert.deepEqual(line.verdicts.map((v) => v.state), ["ok", "unfit", "unchecked"]);
});

// ── types: a warning, never a block ────────────────────────────────────

test("a value that is a list in a number or true-or-false field of an Output warns; text and a list field never do", () => {
  const output = (type, value) => node(OUTPUT, "Output", "output", { outputs: [{ name: "n", type, value }] });
  const more = { listed: () => true, valueType: (id, path) => (id === AGENT && path === "data.tags" ? "list" : id === FETCH && path === "data.status" ? "number" : undefined) };
  const warn = (type, value) => only(judge(graph({}, [output(type, value)]), more));
  const number = warn("number", ref(AGENT, "data.tags"));
  assert.deepEqual({ state: number.state, code: number.code, from: number.valueType, to: number.placeType }, { state: "warning", code: "type_conflict", from: "list", to: "number" });
  assert.equal(warn("boolean", ref(AGENT, "data.tags")).state, "warning");
  assert.equal(warn("boolean", ref(FETCH, "data.status")).state, "warning", "a number is no true or false");
  for (const type of ["text", "list"]) assert.equal(warn(type, ref(AGENT, "data.tags")).state, "ok", type);
  assert.equal(warn("number", ref(FETCH, "data.status")).state, "ok");
  assert.equal(warn("number", `${ref(AGENT, "data.tags")} more`).state, "ok", "only a value that is the one reference is judged: the text around it decides what is read");
  assert.equal(warn("number", ref(AGENT, "data.unknown")).state, "ok", "a type that is not known is never a conflict");
});

test("typeConflictOf: only a conflict the server's coercion makes certain", () => {
  assert.equal(typeConflictOf("list", "number"), true);
  assert.equal(typeConflictOf("object", "boolean"), true);
  assert.equal(typeConflictOf("flag", "number"), true);
  assert.equal(typeConflictOf("number", "boolean"), true);
  for (const [from, to] of [["text", "number"], ["text", "boolean"], ["any", "number"], ["list", "text"], ["number", "list"], ["flag", "list"], ["object", "list"], ["number", "number"], ["list", "list"], [undefined, "number"], ["list", undefined]]) {
    assert.equal(typeConflictOf(from, to), false, `${from} into ${to}`);
  }
});

test("a line with a warning and an unfit reference is unfit; a line with a warning only is a warning", () => {
  const output = node(OUTPUT, "Output", "output", { outputs: [{ name: "n", type: "number", value: ref(AGENT, "data.tags") }, { name: "m", type: "text", value: ref(AGENT, "file:nope.md") }] });
  const more = { valueType: (id, path) => (path === "data.tags" ? "list" : undefined) };
  const [line] = [...judge(graph({}, [output]), more).lines.values()];
  assert.equal(line.state, "unfit");
  const [only2] = [...judge(graph({}, [node(OUTPUT, "Output", "output", { outputs: [output.config.outputs[0]] })]), more).lines.values()];
  assert.equal(only2.state, "warning");
});

test("nothing is stored or changed: the nodes come back as they were and the verdicts are plain data", () => {
  const nodes = graph({ url: ref(GONE, "output"), body: ref(AGENT, "data.removed") });
  const before = JSON.stringify(nodes);
  const verdicts = judge(nodes, { format: () => [] });
  assert.equal(JSON.stringify(nodes), before);
  assert.doesNotThrow(() => JSON.stringify([...verdicts.lines.values()]));
});

test("the shapes the live graphs have: a condition of an If node, the inputs of an agent, a Code node's input files", () => {
  const nodes = graph(
    {},
    [
      node(ID(10), "Check", "if", { conditions: { type: "group", items: [{ left: ref(GONE, "data.result"), operator: "equals", right: "pass" }] } }),
      node(ID(11), "Ask", "agent", { agent_id: "a1", inputs: `who = ${ref(FETCH, "output")}\nbody = ${ref(GONE, "file:body.md")}` }),
      node(ID(12), "Run", "script", { code: "cat in.txt", input_files: `in.txt = ${ref(WORKBENCH, "file:current")}` }),
    ],
  );
  const verdicts = judge(nodes);
  assert.deepEqual(verdicts.broken.map((b) => [b.reader, b.key, b.path, b.code]), [[ID(10), "conditions", ["items", 0, "left"], "node_missing"], [ID(11), "inputs", [], "node_missing"]]);
  assert.deepEqual([...verdicts.lines.values()].map((line) => line.state), ["ok", "ok"], "the lines that are there are fine (a Workbench's files depend on the run)");
});

// ── the list of values the explorer offers, as the facts `listed` and `valueType` ──

test("the explorer's list tells which values a node has and of what type: the same list the suggestions read", async () => {
  const { candidatesFor } = await import(`${JS}reference-completion.js`);
  const { valueIndexOf } = await import(`${JS}mapping-validity-model.js`);
  const nodes = [node(FETCH, "Fetch", "http"), node(AGENT, "Agent", "agent", { agent_id: "a1" })];
  const answers = (n) => (n.id === AGENT ? [{ name: "verdict", type: "text" }, { name: "tags", type: "list" }] : []);
  const index = valueIndexOf(candidatesFor(nodes, { kinds, answers }));
  assert.equal(index.listed(FETCH, "data.status"), true);
  assert.equal(index.valueType(FETCH, "data.status"), "number");
  assert.equal(index.listed(FETCH, "data.json"), false, "a key the manifest does not list");
  assert.equal(index.listed(AGENT, "data.usage"), true, "a step on the way to a value the list has");
  assert.equal(index.valueType(AGENT, "data.tags"), "list");
  assert.equal(index.valueType(AGENT, "data.verdict"), "text");
  assert.equal(index.valueType(AGENT, "file:output.md"), "text");
  assert.equal(index.listed(AGENT, "data.verdict"), true);
  assert.equal(index.listed(ID(8), "data.status"), false, "a node that is not in the list");
  assert.equal(index.valueType(FETCH, "data.json"), undefined);
});

test("a broken reference can be taken out of its setting like any other: its place is the one the text model cuts at", async () => {
  const { removeOccurrence } = await import(`${JS}mapping-text-model.js`);
  const nodes = graph({ url: `http://x/${ref(GONE, "output")}/y` });
  const [found] = brokenOf(nodes, { kinds });
  assert.equal(removeOccurrence(nodes.at(-1).config.url, found), "http://x//y");
});

// ── what the server's check says of a reference (ADR-164) ──

/** What the check says, as `verdictsFrom` gives it: by the node that holds the reference and its text. */
const said = (...entries) => (reader, text) => {
  const entry = entries.find(([r, t]) => r === reader && t === text);
  return entry ? { code: entry[2] } : undefined;
};

test("a name that no node has is marked only when the check says so: it may be a node of another action, and then the check says the flow's word, not a missing node", () => {
  const nodes = graph({ url: "${(Nobody).output} ${node.other.output}" });
  assert.deepEqual(brokenOf(nodes, { kinds }), [], "without the check the editor cannot tell");
  assert.deepEqual(brokenOf(nodes, { kinds, server: said() }), [], "the check said nothing of them (a name of another action is a finding about the flow, which is not kept)");
  const found = brokenOf(nodes, { kinds, server: said([READER, "${(Nobody).output}", "node_missing"]) });
  assert.deepEqual(found.map((b) => [b.reader, b.key, b.shown, b.code, b.name]), [[READER, "url", "${(Nobody).output}", "node_missing", "Nobody"]]);
  assert.deepEqual(found[0].span, [0, "${(Nobody).output}".length]);
  const all = judge(nodes, { server: said([READER, "${(Nobody).output}", "node_missing"]) });
  assert.equal(all.broken.length, 1);
  assert.deepEqual(all.brokenBy.get(READER).map((b) => b.code), ["node_missing"]);
});

test("the server's code wins over the editor's where both judge a reference, and the editor keeps what it knows for the words", () => {
  const nodes = graph({ url: "${node:Twin.output}" }, [node(ID(10), "Twin", "http"), node(ID(11), "Twin", "http")]);
  const own = brokenOf(nodes, { kinds });
  assert.deepEqual(own.map((b) => [b.code, b.name, b.shared]), [["reference_unknown_node", "Twin", true]]);
  const found = brokenOf(nodes, { kinds, server: said([READER, "${node:Twin.output}", "reference_unknown_node"]) });
  assert.deepEqual(found.map((b) => [b.code, b.name, b.shared]), [["reference_unknown_node", "Twin", true]]);
  const gone = graph({ url: ref(GONE, "output") });
  const other = brokenOf(gone, { kinds, server: said([READER, ref(GONE, "output"), "reference_malformed"]) });
  assert.deepEqual(other.map((b) => b.code), ["reference_malformed"], "the server says what it says");
});

test("a reference the editor calls broken is not broken when the check says that the node is there and the value is not", () => {
  const nodes = graph({ url: ref(GONE, "output") });
  assert.deepEqual(brokenOf(nodes, { kinds, server: said([READER, ref(GONE, "output"), "node_no_result"]) }), []);
});

test("a reference the check does not mention keeps the verdict of the editor: the check may not be there, or not asked yet", () => {
  const nodes = graph({ url: `${ref(GONE, "output")} ${ref(AGENT, "data.removed")}` });
  const more = { format: (n) => (n.id === AGENT ? [{ name: "verdict", type: "text" }] : null), server: said() };
  const verdicts = judge(nodes, more);
  assert.deepEqual(verdicts.broken.map((b) => b.code), ["node_missing"]);
  assert.equal(only(judge(graph({ url: ref(AGENT, "data.removed") }), more)).code, "data_field_missing", "the check does not look at a field the answer format lost");
});

test("the check says that a value does not fit where the editor cannot tell", () => {
  const text = ref(SCRIPT, "data.rows.length");
  const nodes = graph({ url: text });
  assert.equal(only(judge(nodes)).state, "unchecked", "a Code node's data is free: the editor does not judge it");
  const found = only(judge(nodes, { server: said([READER, text, "not_a_list"]) }));
  assert.deepEqual({ state: found.state, code: found.code, field: found.field, lists: found.lists }, { state: "unfit", code: "not_a_list", field: "rows", lists: [] });
  const file = ref(WORKBENCH, "file:b.md");
  const bench = only(judge(graph({ url: file }), { server: said([READER, file, "node_no_files"]) }));
  assert.deepEqual({ state: bench.state, code: bench.code, file: bench.file }, { state: "unfit", code: "node_no_files", file: "b.md" });
  const none = ref(TRIGGER, "output");
  assert.equal(only(judge(graph({ url: none }), { server: said([READER, none, "node_no_result"]) })).code, "node_no_result");
});

test("where the editor also says unfit its own verdict stays: a field the answer format lost has better words than 'not a list'", () => {
  const text = ref(AGENT, "data.removed.length");
  const more = { format: (n) => (n.id === AGENT ? [{ name: "verdict", type: "text" }] : null), server: said([READER, text, "not_a_list"]) };
  const found = only(judge(graph({ url: text }), more));
  assert.deepEqual({ state: found.state, code: found.code, field: found.field, fields: found.fields }, { state: "unfit", code: "data_field_missing", field: "removed", fields: ["verdict"] });
});

test("the verdict of the check is for one reference: another text in the same setting is judged by the editor alone", () => {
  const text = ref(SCRIPT, "data.rows.length");
  const other = ref(SCRIPT, "data.other.length");
  const nodes = graph({ url: `${text} ${other}` });
  const [first, second] = [...judge(nodes, { server: said([READER, text, "not_a_list"]) }).lines.values()][0].verdicts;
  assert.equal(first.state, "unfit");
  assert.equal(second.state, "unchecked");
});

test("a verdict the editor draws is plain data, with the server's too", () => {
  const text = ref(SCRIPT, "data.rows.length");
  const verdicts = judge(graph({ url: text }), { server: said([READER, text, "not_a_list"]) });
  assert.deepEqual(JSON.parse(JSON.stringify(only(verdicts))), only(verdicts));
});

// ── a reference to the result of an action or pipeline node (ADR-169) ──

const GREET = ID(20);
const CALLED = ID(21);
const placement = (id, kind, name) => node(id, name, kind, {});
/** A graph with an action node and a pipeline node whose contracts the editor holds; `contracts` is what the editor read of them, by node id. */
const placed = (readerConfig, contracts = new Map()) => ({
  nodes: [node(TRIGGER, "Trigger", "trigger"), placement(GREET, "action", "Greet"), placement(CALLED, "pipeline", "Called"), node(READER, "Reader", "action", readerConfig)],
  more: { contract: (n) => contracts.get(n.id) ?? null, ...{ listed: () => false } },
});

test("a reference to an output the action does not declare does not fit, before the check has answered, with the outputs it has", () => {
  const text = ref(GREET, "data.nothing");
  const { nodes, more } = placed({ input_values: { who: text } }, new Map([[GREET, { outputs: ["count", "greeting"] }]]));
  const found = only(judge(nodes, more));
  assert.deepEqual({ state: found.state, code: found.code, field: found.field, outputs: found.outputs, placement: found.placement }, { state: "unfit", code: "output_missing", field: "nothing", outputs: ["count", "greeting"], placement: "action" });
  assert.equal([...judge(nodes, more).lines.values()][0].state, "unfit", "the line is drawn as one that does not fit");
});

test("an output the action declares, a path inside it and a reference that is no data are fine", () => {
  const { nodes, more } = placed({ input_values: { a: ref(GREET, "data.greeting"), b: ref(GREET, "data.greeting.length"), c: ref(GREET, "output") } }, new Map([[GREET, { outputs: ["greeting"] }]]));
  const [line] = [...judge(nodes, more).lines.values()];
  assert.deepEqual(line.verdicts.map((v) => v.state), ["ok", "ok", "ok"]);
});

test("the editor does not judge a placement whose contract it does not hold: it may not be read yet, and a false alarm is worse than none", () => {
  const { nodes, more } = placed({ input_values: { who: ref(GREET, "data.nothing") } });
  assert.equal(only(judge(nodes, more)).state, "ok");
  assert.equal(only(judge(nodes, { ...more, contract: undefined })).state, "ok", "a caller that gives no contracts is not judged either");
});

test("a pipeline node is judged by the outputs of the pipeline it calls", () => {
  const { nodes, more } = placed({ input_values: { who: ref(CALLED, "data.nothing") } }, new Map([[CALLED, { outputs: ["answer"] }]]));
  const found = only(judge(nodes, more));
  assert.deepEqual([found.code, found.placement, found.outputs], ["output_missing", "pipeline", ["answer"]]);
});

test("an action that declares no outputs has no data to read: the same code, with no outputs to name", () => {
  const { nodes, more } = placed({ input_values: { who: ref(GREET, "data.greeting") } }, new Map([[GREET, { outputs: [] }]]));
  const found = only(judge(nodes, more));
  assert.deepEqual([found.code, found.outputs], ["output_missing", []]);
});

test("the server's word wins for a placement: placement_no_contract is its alone, and output_missing takes the outputs the editor holds", () => {
  const text = ref(GREET, "data.greeting");
  const { nodes, more } = placed({ input_values: { who: text } });
  const none = only(judge(nodes, { ...more, server: said([READER, text, "placement_no_contract"]) }));
  assert.deepEqual({ state: none.state, code: none.code, placement: none.placement }, { state: "unfit", code: "placement_no_contract", placement: "action" });
  const held = placed({ input_values: { who: text } }, new Map([[GREET, { outputs: ["count"] }]]));
  const missing = only(judge(held.nodes, { ...held.more, server: said([READER, text, "output_missing"]) }));
  assert.deepEqual([missing.code, missing.field, missing.outputs], ["output_missing", "greeting", ["count"]]);
  const unknown = only(judge(nodes, { ...more, server: said([READER, text, "output_missing"]) }));
  assert.deepEqual([unknown.code, unknown.outputs], ["output_missing", []], "the check is asked before the contract is read: no outputs are named");
});

test("a contract with no outputs that the check says has no contract at all is told with the check's word", () => {
  const text = ref(GREET, "data.greeting");
  const { nodes, more } = placed({ input_values: { who: text } }, new Map([[GREET, { outputs: [] }]]));
  assert.equal(only(judge(nodes, more)).code, "output_missing", "before the check has answered");
  assert.equal(only(judge(nodes, { ...more, server: said([READER, text, "placement_no_contract"]) })).code, "placement_no_contract");
});

test("a placement that the check judges fine and the editor does not is judged by the check: the editor never says placement_no_contract alone", () => {
  const text = ref(GREET, "data.greeting");
  const { nodes, more } = placed({ input_values: { who: text } }, new Map([[GREET, { outputs: ["greeting"] }]]));
  assert.equal(only(judge(nodes, more)).state, "ok");
});

// ── the places of guards (ADR-177 P7) ──

test("a broken reference in the place of a guard is told at the node the guard watches, with the guard and the input it stands in", () => {
  const nodes = [node(FETCH, "Fetch", "http"), node(READER, "Reader", "http")];
  const attachment = "a1b2c3d4-0000-4000-8000-000000000001";
  const guards = [{ id: attachment, reader: READER, guard: "Health", input_values: { history: `x ${ref(GONE, "output")}`, rounds: ref(FETCH, "output") } }];
  const broken = brokenOf(nodes, { kinds, guards });
  assert.equal(broken.length, 1);
  assert.deepEqual(
    { reader: broken[0].reader, key: broken[0].key, path: broken[0].path, code: broken[0].code, guard: broken[0].guard },
    { reader: READER, key: `guard:${attachment}`, path: ["history"], code: "node_missing", guard: { attachmentId: attachment, name: "Health", input: "history" } },
  );
  const validity = validityOf(nodes, mappingOf(nodes, guards), { kinds, guards });
  assert.deepEqual([...validity.brokenBy.keys()], [READER], "the badge of the watched node counts it");
  assert.deepEqual([...validity.lines.values()].map((line) => line.state), ["ok"], "the reference that is there is a line, judged like any other");
  assert.equal(brokenOf(nodes, { kinds }).length, 0, "without the guards nothing of their places is judged");
});

test("the check's word on a reference in a guard's place is found by the watched node and the text, as for a setting", () => {
  const nodes = [node(FETCH, "Fetch", "http"), node(READER, "Reader", "http")];
  const text = ref(FETCH, "data.missing");
  const guards = [{ id: "a1", reader: READER, guard: "Health", input_values: { history: text } }];
  const server = (reader, shown) => (reader === READER && shown === text ? { code: "node_no_result" } : undefined);
  const validity = validityOf(nodes, mappingOf(nodes, guards), { kinds, guards, server });
  assert.deepEqual([...validity.lines.values()].map((line) => [line.state, line.verdicts[0].code]), [["unfit", "node_no_result"]]);
});

// ── the inputs of the Trigger as sources: `${input.NAME}` is judged against what the Trigger declares ──
const trig = (inputs) => node(TRIGGER, "Trigger", "trigger", { inputs });
const judgeInputs = (inputs, config) => {
  const nodes = [trig(inputs), node(READER, "Reader", "http", config)];
  return validityOf(nodes, mappingOf(nodes), facts());
};

test("a declared input of the Trigger fits; one that was removed or renamed does not, with the inputs the Trigger has", () => {
  assert.equal([...judgeInputs([{ name: "who", type: "text" }], { url: "${input.who}" }).lines.values()][0].state, "ok");
  const gone = judgeInputs([{ name: "name", type: "text" }], { url: "${input.who}" });
  const verdict = [...gone.lines.values()][0];
  assert.equal(verdict.state, "unfit");
  assert.deepEqual({ code: verdict.verdicts[0].code, field: verdict.verdicts[0].field, inputs: verdict.verdicts[0].inputs }, { code: "input_missing", field: "who", inputs: ["name"] });
  assert.deepEqual(gone.broken, [], "the Trigger is there: the reference is not broken, it only does not fit");
});

test("a typed input the Trigger does not declare is unfit, except in an agent prompt where the agent declares it itself", () => {
  const nodes = [trig([]), node(READER, "Reader", "agent", { user_prompt: "${input.who}", inputs: "a = ${input.who}" })];
  const own = validityOf(nodes, mappingOf(nodes), facts({ agentInputs: () => ["who"] }));
  assert.deepEqual([...own.lines.values()][0].verdicts.map((v) => v.state), ["ok", "unfit"], "the prompt reads the agent's input, the row reads the Trigger's");
  const none = validityOf(nodes, mappingOf(nodes), facts());
  assert.deepEqual([...none.lines.values()][0].verdicts.map((v) => v.code), ["input_missing", "input_missing"]);
});
