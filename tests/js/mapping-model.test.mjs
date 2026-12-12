/* The mapping explorer's model (editor/mapping-model.js): one list with the suggestions of a mapping field, arranged as a tree with a text for each value. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const JS = "../../openartifact/static/js/editor/";
const { buildTree, filterTree, visibleRows, keyStep, activate, fitsField, rootOfNode, segmentsOf, mappingCandidates, insertCompletion, referenceText, kindRoots, withKinds } = await import(`${JS}mapping-model.js`);
const { applyCompletion, candidatesFor, suggestionsFor } = await import(`${JS}reference-completion.js`);

const DESCRIBED = new Map(JSON.parse(readFileSync(new URL("../fixtures/node-types.json", import.meta.url), "utf8")).map((d) => [d.kind, d]));
const kinds = (kind) => DESCRIBED.get(kind);

/** The values of the tree that a click can put in a field, with the rows above them. */
function leaves(roots) {
  const out = [];
  const walk = (entry, root) => {
    if (entry.candidate) out.push({ entry, root });
    entry.children.forEach((c) => walk(c, root));
  };
  for (const root of roots) {
    if (root.reference) out.push({ entry: root, root });
    root.children.forEach((c) => walk(c, root));
  }
  return out;
}

function everyEntry(roots) {
  const out = [];
  const walk = (entry) => {
    out.push(entry);
    entry.children.forEach(walk);
  };
  roots.forEach((r) => r.children.forEach(walk));
  return out;
}

/** A node of every kind that leaves a result, with the settings that make values of their own where the kind has some. */
function nodeOf(kind) {
  const config = {
    agent: { agent_id: "a1", answer_format: [{ name: "verdict", type: "text", description: "The verdict." }, { name: "tags", type: "list" }] },
    set: { fields: "priority = high\nscore:number = 3" },
    code: { sets_variables: "ticket" },
    handover_tool: { fields: [{ name: "summary", type: "text" }, { name: "items", type: "list" }] },
  }[kind];
  return { id: `id-${kind}`, kind, name: `${kind} node`, config };
}

const RESULT_KINDS = [...DESCRIBED.values()].filter((d) => d.produces_result).map((d) => d.kind);

/** What the editor gives the source of a graph: the nodes, an agent's answer format and a handover tool's fields come from the node's settings. */
function sourceOf(nodes) {
  return {
    nodes: () => nodes,
    contracts: () => null,
    answers: (node) => (node.kind === "handover_tool" ? (node.config?.fields ?? []) : node.kind === "agent" ? (node.config?.answer_format ?? []) : []),
  };
}

test("there is a kind that leaves a result for every test below", () => {
  assert.ok(RESULT_KINDS.length >= 19);
  for (const kind of ["agent", "set", "code", "handover_tool", "workbench", "http"]) assert.ok(RESULT_KINDS.includes(kind), kind);
});

test("the explorer and the suggestions of a field read one list: for every kind each value of the explorer is a suggestion and the other way round", () => {
  for (const kind of RESULT_KINDS) {
    const node = nodeOf(kind);
    const source = sourceOf([node]);
    const all = mappingCandidates(source, { kinds });
    const suggested = candidatesFor([node], { kinds, exceptId: null, answers: source.answers, contracts: source.contracts });
    assert.deepEqual(all.map((c) => c.insert), suggested.map((c) => c.insert), `${kind}: the same list in the same order`);
    const roots = buildTree(all);
    const mine = all.filter((c) => c.nodeId === node.id && c.head.startsWith("node:"));
    const root = rootOfNode(roots, node.id);
    assert.ok(root, `${kind} has a place in the tree`);
    const inTree = leaves([root]).map(({ entry }) => entry.candidate.insert).sort();
    assert.deepEqual(inTree, mine.filter((c) => c.complete).map((c) => c.insert).sort(), `${kind}: every value that can be put in a field is a leaf of the tree`);
    // what the suggestions offer once the node is typed (at most forty of them) is in the tree
    const typed = suggestionsFor(all, mine[0].head).map((c) => c.insert);
    for (const insert of typed) assert.ok(inTree.includes(insert) || mine.some((c) => c.insert === insert && !c.complete), `${kind}: ${insert}`);
    // the references the explorer gives are exactly the text the suggestion writes into a field
    for (const { entry } of leaves([root])) assert.equal(entry.reference, `\${${entry.candidate.insert}}`);
  }
});

test("every value the manifests declare has a text and a type in the explorer, in English", () => {
  for (const kind of RESULT_KINDS) {
    const roots = buildTree(mappingCandidates(sourceOf([nodeOf(kind)]), { kinds }));
    for (const { entry } of leaves(roots)) {
      assert.ok(entry.info.length > 8, `${kind}: ${entry.path} has a text`);
      assert.ok(["text", "number", "flag", "list", "object", "any"].includes(entry.valueType), `${kind}: ${entry.path}: ${entry.valueType}`);
    }
  }
});

test("a kind's own text and type win over the general ones, and the general ones fill in where a kind says nothing", () => {
  const roots = buildTree(mappingCandidates(sourceOf([nodeOf("agent")]), { kinds }));
  const root = rootOfNode(roots, "id-agent");
  const by = (path) => leaves([root]).find(({ entry }) => entry.path === path)?.entry;
  assert.match(by("output").info, /final answer/);
  assert.equal(by("data.usage.total_tokens").valueType, "number");
  assert.match(by("file:system_prompt.md").info, /system prompt/);
  assert.match(by("success").info, /passed/, "a field every result has: the general text");
  assert.equal(by("success").valueType, "flag");
});

test("the values that come from the settings of a node say so and are the ones the suggestions derive", () => {
  const roots = buildTree(mappingCandidates(sourceOf([nodeOf("agent"), nodeOf("set"), nodeOf("handover_tool")]), { kinds }));
  const agent = leaves([rootOfNode(roots, "id-agent")]).map((l) => l.entry);
  const verdict = agent.find((e) => e.path === "data.verdict");
  assert.equal(verdict.origin, "settings");
  assert.equal(verdict.info, "The verdict.");
  assert.equal(agent.find((e) => e.path === "data.tags.length").valueType, "number", "a list field is offered as a list, its length and its first item");
  const set = leaves([rootOfNode(roots, "id-set")]).map((e) => e.entry);
  assert.deepEqual(set.filter((e) => e.origin === "settings").map((e) => e.path).sort(), ["data.priority", "data.score"]);
  const handover = leaves([rootOfNode(roots, "id-handover_tool")]).map((e) => e.entry);
  assert.ok(handover.some((e) => e.path === "data.summary" && e.origin === "settings"));
  const variables = roots.find((r) => r.id === "general:var.");
  assert.ok(variables.children.some((c) => c.label === "priority") && variables.children.some((c) => c.label === "score"));
});

test("the general sources come first: the card, now and the variables, each as a root; secrets are never listed", () => {
  const all = mappingCandidates(sourceOf([nodeOf("set")]), { kinds, cardFields: [{ name: "priority", label: "Priority" }] });
  const roots = buildTree(all);
  assert.deepEqual(roots.slice(0, 3).map((r) => r.id), ["general:card.", "general:now", "general:var."]);
  const card = roots[0];
  assert.deepEqual(card.children.map((c) => c.label), ["title", "body", "text", "number", "priority"]);
  assert.equal(roots[1].reference, "${now}");
  const withSecrets = candidatesFor([nodeOf("set")], { kinds, secrets: ["TOKEN"], allowSecrets: true });
  assert.ok(withSecrets.some((c) => c.insert === "secret:TOKEN"), "the suggestions can offer a secret");
  assert.ok(!buildTree(all).some((r) => r.id.includes("secret")));
  assert.ok(!all.some((c) => c.head === "secret:"), "the explorer's list has none");
});

test("data keys with dots are steps of the tree, a list opens into its length and first item, a file name keeps its dots", () => {
  assert.deepEqual(segmentsOf("data.usage.total_tokens"), ["data", "usage", "total_tokens"]);
  assert.deepEqual(segmentsOf("file:output.md"), ["file:", "output.md"]);
  assert.deepEqual(segmentsOf("data."), ["data"]);
  const roots = buildTree(mappingCandidates(sourceOf([nodeOf("agent"), nodeOf("workbench")]), { kinds }));
  const data = rootOfNode(roots, "id-agent").children.find((c) => c.label === "data");
  assert.equal(data.reference, null, "data. is only the way on: a key follows");
  const usage = data.children.find((c) => c.label === "usage");
  assert.equal(usage.reference, null);
  assert.equal(usage.children[0].reference, `\${node:agent node.data.usage.total_tokens}`);
  const files = rootOfNode(roots, "id-workbench").children.find((c) => c.label === "data").children.find((c) => c.label === "files");
  assert.equal(files.valueType, "list");
  assert.deepEqual(files.children.map((c) => c.label), ["length", "0"]);
  const output = rootOfNode(roots, "id-agent").children.find((c) => c.label === "file:");
  assert.deepEqual(output.children.map((c) => c.label), ["output.md", "system_prompt.md", "user_prompt.md"]);
});

test("an action or a pipeline without outputs has no root; one with outputs shows them with their descriptions", () => {
  const nodes = [
    { id: "p1", kind: "action", name: "No outputs", definition_name: "No outputs" },
    { id: "p2", kind: "action", name: "Summarise", definition_name: "Summarise" },
    { id: "p3", kind: "pipeline", name: "Inputs only", definition_name: "Inputs only" },
  ];
  const contracts = (node) =>
    ({
      p1: null,
      p2: { outputs: ["summary", "items"], lists: ["items"], fields: [{ name: "summary", type: "text", description: "The summary." }, { name: "items", type: "list" }] },
      p3: { outputs: [], lists: [], fields: [] },
    })[node.id];
  const roots = buildTree(mappingCandidates({ nodes: () => nodes, contracts, answers: () => [] }, { kinds }));
  assert.equal(rootOfNode(roots, "p1"), null);
  assert.equal(rootOfNode(roots, "p3"), null, "its inputs are no outputs");
  const root = rootOfNode(roots, "p2");
  const entries = leaves([root]).map((l) => l.entry);
  assert.ok(entries.some((e) => e.path === "data.summary" && e.info === "The summary." && e.valueType === "text" && e.origin === "contract"));
  assert.ok(entries.some((e) => e.path === "data.items.length"));
  assert.ok(!entries.some((e) => e.path === "output"), "an action leaves its outputs as data, not as text");
});

test("the branch nodes of a pipeline, in a stage and on the line between the stages, have a root with their output and data; the Timer's say that it only waits", () => {
  const nodes = [
    { id: "w", kind: "action", name: "Write", definition_name: "Write" },
    { id: "i", kind: "if", name: "Decide", stage_id: "s1" },
    { id: "s", kind: "switch", name: "Route", stage_id: null },
    { id: "t", kind: "timer", name: "Pause", stage_id: null },
    { id: "g", kind: "stage", name: "Stage 1" },
  ];
  const contracts = (node) => (node.id === "w" ? { outputs: ["greeting"], lists: [], fields: [{ name: "greeting", type: "text" }] } : null);
  const roots = buildTree(mappingCandidates({ nodes: () => nodes, contracts, answers: () => [] }, { kinds })).filter((r) => r.kind === "node");
  assert.deepEqual(roots.map((r) => r.nodeId), ["w", "i", "s", "t"], "a stage leaves nothing");
  const names = { i: "Decide", s: "Route", t: "Pause" }; // a reference shows the node by its name; it is stored by its id
  for (const id of ["i", "s", "t"]) {
    const entries = everyEntry([rootOfNode(roots, id)]);
    assert.ok(entries.some((e) => e.path === "output" && e.reference === `\${node:${names[id]}.output}`), id);
    assert.ok(entries.some((e) => e.path === "data" && e.valueType === "object"), id);
  }
  const said = (id, path) => everyEntry([rootOfNode(roots, id)]).find((e) => e.path === path).info;
  assert.match(said("i", "output"), /pass or not_pass/);
  assert.match(said("s", "output"), /case_1/);
  assert.equal(said("t", "output"), "Empty: the node only waits.");
});

test("a node that leaves nothing (a trigger, an output, a tool without a result) has no root", () => {
  const nodes = [{ id: "t", kind: "trigger", name: "Trigger" }, { id: "o", kind: "output", name: "Output" }];
  assert.deepEqual(buildTree(mappingCandidates(sourceOf(nodes), { kinds })).filter((r) => r.kind === "node"), []);
});

test("the search finds a node by its name, a value by its path and its text, and opens what it found", () => {
  const roots = buildTree(mappingCandidates(sourceOf([nodeOf("agent"), nodeOf("workbench"), nodeOf("http")]), { kinds }));
  const names = (found) => found.filter((r) => r.kind === "node").map((r) => r.nodeId);
  assert.deepEqual(names(filterTree(roots, "workbench")), ["id-workbench"]);
  assert.deepEqual(filterTree(roots, "workbench")[0].open, false, "a name only finds the node: nothing opens");
  const byPath = filterTree(roots, "total_tokens");
  assert.deepEqual(names(byPath), ["id-agent"]);
  assert.equal(byPath[0].open, true);
  assert.deepEqual(leaves(byPath).map((l) => l.entry.path), ["data.usage.total_tokens"]);
  const byText = filterTree(roots, "content type");
  assert.deepEqual(leaves(byText).map((l) => l.entry.path), ["data.content_type"]);
  const both = filterTree(roots, "agent verdict");
  assert.deepEqual(leaves(both).map((l) => l.entry.path), ["data.verdict"], "every word must be found: the name of the node and the path");
  assert.deepEqual(filterTree(roots, "no such value anywhere"), []);
  assert.equal(filterTree(roots, "  "), roots);
  assert.deepEqual(names(filterTree(roots, "Agent NODE")), ["id-agent"], "the case does not matter");
});

test("the rows the tree shows follow what is open, and a search opens what it found", () => {
  const roots = buildTree(mappingCandidates(sourceOf([nodeOf("http")]), { kinds }));
  const closed = visibleRows(roots, new Set());
  assert.ok(closed.every((r) => r.depth === 0) && closed.some((r) => r.id === "node:id-http"));
  const opened = visibleRows(roots, new Set(["node:id-http"]));
  assert.ok(opened.some((r) => r.id === "node:id-http/output" && r.depth === 1));
  assert.ok(!opened.some((r) => r.id.startsWith("node:id-http/data/")), "data is closed");
  const dataOpen = visibleRows(roots, new Set(["node:id-http", "node:id-http/data"]));
  assert.ok(dataOpen.some((r) => r.id === "node:id-http/data/status" && r.depth === 2 && r.parent === "node:id-http/data"));
  const searched = filterTree(roots, "status code");
  assert.ok(visibleRows(searched, new Set(), true).some((r) => r.id === "node:id-http/data/status"));
  assert.ok(!visibleRows(searched, new Set(), false).some((r) => r.id === "node:id-http/data/status"));
});

test("the keys of the tree are those of the WAI-ARIA tree pattern", () => {
  const roots = buildTree(mappingCandidates(sourceOf([nodeOf("http")]), { kinds }));
  const rows = visibleRows(roots, new Set(["node:id-http", "node:id-http/data"]));
  const at = (id) => rows.findIndex((r) => r.id === id);
  const root = "node:id-http";
  assert.deepEqual(keyStep(rows, root, "ArrowDown"), { focus: rows[at(root) + 1].id });
  assert.deepEqual(keyStep(rows, rows[0].id, "ArrowUp"), { focus: rows[0].id }, "no wrap");
  assert.deepEqual(keyStep(rows, root, "End"), { focus: rows.at(-1).id });
  assert.deepEqual(keyStep(rows, rows.at(-1).id, "Home"), { focus: rows[0].id });
  assert.deepEqual(keyStep(rows, root, "ArrowRight"), { focus: rows[at(root) + 1].id }, "open: the first child");
  assert.deepEqual(keyStep(rows, root, "ArrowLeft"), { focus: root, toggle: "close" });
  assert.deepEqual(keyStep(rows, "node:id-http/data/status", "ArrowLeft"), { focus: "node:id-http/data" }, "a leaf: its parent");
  assert.deepEqual(keyStep(rows, "node:id-http/data/status", "ArrowRight"), { focus: "node:id-http/data/status" });
  const closedRows = visibleRows(roots, new Set());
  assert.deepEqual(keyStep(closedRows, root, "ArrowRight"), { focus: root, toggle: "open" });
  assert.equal(keyStep(closedRows, root, "a"), null);
  assert.equal(keyStep([], root, "ArrowDown"), null);
});

test("Enter chooses a value that can go in a field and opens or closes a branch", () => {
  const roots = buildTree(mappingCandidates(sourceOf([nodeOf("http")]), { kinds }));
  const rows = visibleRows(roots, new Set(["node:id-http", "node:id-http/data"]));
  const row = (id) => rows.find((r) => r.id === id);
  assert.equal(activate(row("node:id-http/output")).choose.reference, "${node:http node.output}");
  assert.deepEqual(activate(row("node:id-http/data")), { toggle: "close" });
  assert.deepEqual(activate(row("node:id-http")), { toggle: "close" });
  assert.deepEqual(activate(visibleRows(roots, new Set()).find((r) => r.id === "node:id-http")), { toggle: "open" });
});

test("a reference goes in at the caret or in place of the selection in the form a suggestion writes, and a prompt takes only the card and the inputs", () => {
  const roots = buildTree(mappingCandidates(sourceOf([nodeOf("http")]), { kinds }));
  const status = leaves(roots).find((l) => l.entry.path === "data.status").entry;
  assert.deepEqual(insertCompletion("a  b", 2, 2, status.candidate), { text: "a ${node:http node.data.status} b", caret: 31 });
  assert.equal(insertCompletion("keep OLD end", 5, 8, status.candidate).text, "keep ${node:http node.data.status} end");
  assert.equal(insertCompletion("x}", 1, 1, status.candidate).text, "x${node:http node.data.status}}", "nothing is taken over: no reference was being typed");
  // what the suggestion writes for the same value is the same text
  const typed = "${node:http node.data.sta";
  const written = applyCompletion(typed, typed.length, { start: 0 }, status.candidate).text;
  assert.equal(written, referenceText(status.candidate));
  assert.equal(written, status.reference);
  const card = buildTree(mappingCandidates(sourceOf([]), { kinds }))[0].children[0];
  assert.equal(fitsField(status, "prompt"), false);
  assert.equal(fitsField(card, "prompt"), true);
  assert.equal(fitsField(status, "all"), true);
  assert.equal(fitsField(status, undefined), true);
});

test("a field of a guard's place off a node takes a node's value, the card and a variable, but the inputs and the loop of an action are copied (ADR-177 §5.6)", () => {
  const trigger = { id: "t", kind: "trigger", name: "Trigger", config: { inputs: [{ name: "max_rounds", type: "number" }] } };
  const roots = buildTree(mappingCandidates({ ...sourceOf([nodeOf("http"), trigger]), loopNames: () => ["item"] }, { kinds, loopNames: ["item"] }));
  const all = leaves(roots).map((l) => l.entry);
  const by = (insert) => all.find((e) => e.candidate?.insert === insert);
  const status = all.find((e) => e.path === "data.status");
  assert.equal(fitsField(status, "guard"), true);
  assert.equal(fitsField(by("card.title"), "guard"), true);
  assert.ok(by("input.max_rounds"), "the explorer lists the action's input");
  assert.equal(fitsField(by("input.max_rounds"), "guard"), false);
  assert.equal(fitsField(by("input.max_rounds"), "all"), true, "on a node it goes in");
  const loop = { candidate: { insert: "loop.item" } };
  assert.equal(fitsField(loop, "guard"), false);
  assert.equal(fitsField(loop, "all"), true);
});

test("two nodes of one name are told apart as the suggestions do, and a node keeps its place by its id when it is renamed", () => {
  const nodes = [{ ...nodeOf("http"), id: "h1", name: "Call" }, { ...nodeOf("http"), id: "h2", name: "Call" }];
  const roots = buildTree(mappingCandidates(sourceOf(nodes), { kinds }));
  assert.deepEqual(roots.filter((r) => r.kind === "node").map((r) => r.label), ["Call #1", "Call #2"]);
  assert.equal(rootOfNode(roots, "h2").children[0].reference.startsWith("${node:Call #2."), true);
  const renamed = buildTree(mappingCandidates(sourceOf([{ ...nodes[0], name: "Fetch" }]), { kinds }));
  assert.equal(rootOfNode(renamed, "h1").label, "Fetch");
});

const OFFERED = [...DESCRIBED.values()].filter((d) => d.addable && d.scopes.includes("action"));

test("the catalogue lists every kind the editor offers, each with the values it leaves, and nothing in it can be put in a field", () => {
  const roots = kindRoots(OFFERED, { kinds });
  assert.deepEqual(roots.map((r) => r.label), OFFERED.map((d) => d.label), "every offered kind, in the order given, once");
  assert.ok(roots.every((r) => r.kind === "kind" && r.nodeId === null));
  const http = roots.find((r) => r.id === "kind:http");
  assert.ok(http.children.length > 0, "a kind that leaves a result opens into its values");
  assert.ok(leaves([http]).length === 0 && !everyEntry([http]).some((e) => e.reference || e.candidate), "no value of a kind is a reference: there is no node yet");
  assert.match(everyEntry([http]).find((e) => e.path === "data.status").info, /HTTP status code/, "the text and the type are the manifest's");
  assert.equal(everyEntry([http]).find((e) => e.path === "data.status").valueType, "number");
  const tool = roots.find((r) => r.id === "kind:http_tool");
  assert.deepEqual(tool.children, [], "a kind that leaves nothing is listed, with a text that says so");
  assert.match(tool.info, /nothing to map/);
});

test("the catalogue of a pipeline says that a linked definition decides what its node leaves", () => {
  const offered = [...DESCRIBED.values()].filter((d) => d.addable && d.scopes.includes("pipeline"));
  const roots = kindRoots(offered, { kinds });
  assert.deepEqual(roots.map((r) => r.id), offered.map((d) => `kind:${d.kind}`));
  const linked = roots.find((r) => r.id === "kind:pipeline");
  assert.match(linked.info, /definition/);
  assert.match(roots.find((r) => r.id === "kind:stage").info, /nothing to map/);
});

test("the catalogue comes after the nodes of the graph and is left out when no kinds are given", () => {
  const nodes = [nodeOf("http")];
  const graph = buildTree(mappingCandidates(sourceOf(nodes), { kinds }));
  assert.deepEqual(withKinds(graph, null, { kinds }), graph);
  const both = withKinds(graph, OFFERED, { kinds });
  assert.deepEqual(both.slice(0, graph.length), graph, "the graph's own roots stay as they are, first");
  assert.deepEqual(both.slice(graph.length).map((r) => r.kind), OFFERED.map(() => "kind"));
  assert.equal(new Set(everyEntry(both).map((e) => e.id)).size, everyEntry(both).length, "an id is used once, so a node and its kind never share a row");
  const found = filterTree(both, "http status");
  assert.ok(found.some((r) => r.kind === "kind" && r.id === "kind:http"), "the search reaches the kinds too");
});

/* An action for guards (ADR-177): the values its guard gives it, the server's one list (tests/fixtures/guard-variables.json is the live answer), one per lane. */
const GUARD_VARIABLES = JSON.parse(readFileSync(new URL("../fixtures/guard-variables.json", import.meta.url), "utf8"));
const { guardValues } = await import("../../openartifact/static/js/guards/model.js");
const { GUARD_ROOT } = await import(`${JS}mapping-model.js`);

test("an action for guards lists the guard values as their own root before the variables, each with its type and text, the ones there only sometimes say when", () => {
  const values = guardValues(GUARD_VARIABLES, [{ id: "b-1", title: "Backlog" }, { id: "d-2", title: "Done" }]);
  const roots = buildTree(mappingCandidates({ ...sourceOf([nodeOf("set")]), guardValues: () => values }, { kinds }));
  const ids = roots.map((r) => r.id);
  assert.equal(GUARD_ROOT, "general:var.guard_");
  assert.ok(ids.indexOf(GUARD_ROOT) >= 0 && ids.indexOf(GUARD_ROOT) < ids.indexOf("general:var."), ids.join(", "));
  const root = roots.find((r) => r.id === GUARD_ROOT);
  assert.equal(root.label, "Guard values");
  assert.equal(root.icon, "shield");
  const byLabel = new Map(root.children.map((c) => [c.label, c]));
  assert.deepEqual(root.children.slice(0, 3).map((c) => c.label), ["name", "firing", "runs"], "the ones always there first, in the order of the list");
  const runs = byLabel.get("runs");
  assert.deepEqual([runs.reference, runs.valueType, runs.info, runs.when], ["${var.guard_runs}", "number", "Rounds of the scope", null]);
  assert.deepEqual([byLabel.get("name").valueType, byLabel.get("name").info], ["text", "Name of the guard"]);
  assert.equal(byLabel.get("elapsed").info, "Time in the scope, in seconds");
  assert.equal(byLabel.get("last_status").valueType, "text");
  const turns = byLabel.get("agent_turns");
  assert.equal(turns.when, "only once an agent did something");
  assert.equal(turns.info, "Agent rounds (only once an agent did something)");
  assert.equal(byLabel.get("agent_since_tool_call").when, "only once an agent called a tool");
  assert.equal(byLabel.get("cost").when, "only when the scope has a cost");
  // the lanes: one value for each lane, named as the engine names it (the hyphens of the id as `_`), with the lane's title
  assert.deepEqual(root.children.filter((c) => c.label.startsWith("lane_")).map((c) => [c.reference, c.info]), [
    ["${var.guard_lane_b_1}", "Artifacts in lane Backlog (only when the condition names a lane)"],
    ["${var.guard_lane_d_2}", "Artifacts in lane Done (only when the condition names a lane)"],
  ]);
  assert.ok(!byLabel.has("lane_"), "the family itself is no value");
  // the variables the graph sets stay a root of their own
  assert.ok(roots.find((r) => r.id === "general:var.").children.every((c) => !c.label.startsWith("guard_")));
});

test("an action for pipelines and a pipeline list no guard values", () => {
  const roots = buildTree(mappingCandidates(sourceOf([nodeOf("set")]), { kinds }));
  assert.ok(!roots.some((r) => r.id === GUARD_ROOT));
  assert.ok(!roots.some((r) => r.children.some((c) => String(c.reference).startsWith("${var.guard_"))));
});
