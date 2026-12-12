import test from "node:test";
import assert from "node:assert/strict";
import { detailsOf, lineLabel } from "../../openartifact/static/js/editor/mapping-details.js";
import { mappingOf } from "../../openartifact/static/js/editor/mapping-lines-model.js";

// The details of a mapping line (editor/mapping-details.js) say what the line is made of and where each reference sits; they read and change nothing.
const ID = (n) => `00000000-0000-4000-8000-00000000000${n}`;
const [GET, FETCH] = [ID(1), ID(2)];
const nodes = new Map([
  [GET, { id: GET, kind: "http", name: "Get comments", config: {} }],
  [FETCH, { id: FETCH, kind: "http", name: "Fetch", config: { url: `http://x/\${node:${GET}.data.items}`, body: `a \${node:${GET}.data.items} b \${node:${GET}.output}` } }],
]);
const words = {
  nameOf: (node) => node.name,
  settingOf: (node, key) => ({ url: "URL", body: "Body" })[key] ?? key,
};
const [line] = mappingOf(nodes).lines;

test("each occurrence is a row with the reference as the editor shows it and the node and setting it sits in, repeats included", () => {
  const details = detailsOf(line, nodes, words);
  assert.equal(details.id, `${GET}>${FETCH}`);
  assert.equal(details.title, "Get comments → Fetch");
  assert.deepEqual(
    details.rows.map((row) => [row.reference, row.node, row.setting, row.where]),
    [
      ["${node:Get comments.data.items}", "Fetch", "URL", "in Fetch, setting URL"],
      ["${node:Get comments.data.items}", "Fetch", "Body", "in Fetch, setting Body"],
      ["${node:Get comments.output}", "Fetch", "Body", "in Fetch, setting Body"],
    ],
  );
});

test("no id is ever shown: a reference is told by the names of the nodes", () => {
  const details = detailsOf(line, nodes, words);
  assert.doesNotMatch(JSON.stringify({ title: details.title, rows: details.rows }), /00000000-0000-4000/); // `id` is the line's own name, not shown
});

test("the name of a line for a screen reader says from where to where, the label, and how many references it holds", () => {
  assert.equal(lineLabel(line, nodes, words.nameOf), "Mapping from Get comments to Fetch: items, output, 3 references. Press Enter to show where they sit.");
  const one = mappingOf(new Map([...nodes, [FETCH, { ...nodes.get(FETCH), config: { url: `\${node:${GET}.output}` } }]])).lines[0];
  assert.equal(lineLabel(one, nodes, words.nameOf), "Mapping from Get comments to Fetch: output, 1 reference. Press Enter to show where it sits.");
});

test("each row can be removed by its own button: it knows which occurrence it is and says what it removes, by names", () => {
  const details = detailsOf(line, nodes, words);
  assert.deepEqual(details.rows.map((row) => row.index), [0, 1, 2]);
  assert.equal(details.rows[1].removeLabel, "Remove ${node:Get comments.data.items} from Fetch, setting Body");
});

// ── what is wrong, in plain words, and what to do ──

const { validityOf, brokenOf } = await import("../../openartifact/static/js/editor/mapping-validity-model.js");
const { brokenDetailsOf, lineLabelWithState, verdictWords } = await import("../../openartifact/static/js/editor/mapping-details.js");
const { readFileSync } = await import("node:fs");
const KINDS = new Map(JSON.parse(readFileSync(new URL("../fixtures/node-types.json", import.meta.url), "utf8")).map((d) => [d.kind, d]));
const GONE = ID(9);

function judged(config, format = null) {
  const list = new Map([
    [GET, { id: GET, kind: "agent", name: "Agent", config: { agent_id: "a1" } }],
    [FETCH, { id: FETCH, kind: "http", name: "Fetch", config }],
  ]);
  const model = mappingOf(list);
  return { list, model, validity: validityOf(list, model, { kinds: (k) => KINDS.get(k), format: (n) => (n.id === GET ? format : null), listed: () => false, valueType: () => undefined }) };
}

test("a reference that does not fit says which node and which field it is, and what to do", () => {
  const { list, model, validity } = judged({ url: `\${node:${GET}.data.removed}` }, [{ name: "verdict", type: "text" }]);
  const details = detailsOf(model.lines[0], list, words, validity.lines.get(model.lines[0].id));
  assert.equal(details.rows[0].state, "unfit");
  assert.equal(details.rows[0].stateLabel, "Does not fit");
  assert.equal(details.rows[0].verdict, "The answer format of Agent has no field removed. Its fields: verdict.");
  assert.equal(details.rows[0].hint, "Put the field back into the answer format, or remove this reference.");
});

test("a reference of a node that is not described, a fixed field and a value the explorer lists say nothing", () => {
  const { list, model, validity } = judged({ url: `\${node:${GET}.output}` }, []);
  const details = detailsOf(model.lines[0], list, words, validity.lines.get(model.lines[0].id));
  assert.equal(details.rows[0].state, "ok");
  assert.equal(details.rows[0].verdict, "");
});

test("a value that depends on the run is said to be not checked, in words", () => {
  const { list, model, validity } = judged({ url: `\${node:${GET}.data.anything}` });
  const details = detailsOf(model.lines[0], list, words, validity.lines.get(model.lines[0].id));
  assert.deepEqual([details.rows[0].state, details.rows[0].stateLabel, details.rows[0].verdict], ["unchecked", "Not checked", "What this value holds depends on the run, so it cannot be checked here."]);
});

test("without verdicts the details are what they were", () => {
  const { rows } = detailsOf(line, nodes, words);
  assert.ok(rows.every((row) => row.state === "ok" && row.verdict === ""));
});

test("the broken references of a node are listed with the node that holds them, where they sit and why they are broken", () => {
  const list = new Map([[FETCH, { id: FETCH, kind: "http", name: "Fetch", config: { url: `\${node:${GONE}.output}`, body: "${node:Missing.output} and ${node:Twin.output}" } }], ["t1", { id: "t1", kind: "http", name: "Twin", config: {} }], ["t2", { id: "t2", kind: "http", name: "Twin", config: {} }]]);
  const found = brokenOf(list, { kinds: (k) => KINDS.get(k) });
  const details = brokenDetailsOf(FETCH, found.filter((b) => b.reader === FETCH), list, words);
  assert.equal(details.id, `broken:${FETCH}`);
  assert.equal(details.title, "Fetch: 3 broken references");
  assert.deepEqual(
    details.rows.map((row) => [row.reference, row.where, row.stateLabel, row.verdict]),
    [
      ["${node:(deleted node).output}", "in Fetch, setting URL", "Broken", "The node this reference names is not in this graph any more (deleted, or in another graph)."],
      ["${node:Missing.output}", "in Fetch, setting Body", "Broken", "No node of this graph is called Missing."],
      ["${node:Twin.output}", "in Fetch, setting Body", "Broken", "More than one node is called Twin, so the reference does not say which one."],
    ],
  );
  assert.ok(details.rows.every((row) => row.hint === "Remove it, then map the value again from the node you mean."));
  assert.equal(details.rows[0].removeLabel, "Remove ${node:(deleted node).output} from Fetch, setting URL");
});

test("a line that does not fit says so to a screen reader, after what it always says", () => {
  const { list, model, validity } = judged({ url: `\${node:${GET}.file:nope.md}` });
  assert.match(lineLabelWithState(model.lines[0], list, words.nameOf, validity.lines.get(model.lines[0].id)), /^Mapping from Agent to Fetch: nope\.md, 1 reference\. Press Enter to show where it sits\. 1 reference does not fit\.$/);
  assert.equal(lineLabelWithState(line, nodes, words.nameOf, undefined), lineLabel(line, nodes, words.nameOf));
});

test("verdictWords: a type conflict is a warning that says the mapping is kept", () => {
  const spoken = verdictWords({ state: "warning", code: "type_conflict", valueType: "list", placeType: "number" }, { node: "Agent" });
  assert.deepEqual([spoken.label, spoken.text], ["Check the type", "The value has the type list, the field takes the type number. The value may be refused when the graph ends. The mapping is kept."]);
});

test("verdictWords: a reference written with a name that no node has says the name; one written with an id says the node is gone", () => {
  const named = verdictWords({ state: "broken", code: "node_missing", name: "Nobody" });
  assert.equal(named.text, "No node is called Nobody, in this graph or in another one.");
  assert.equal(named.hint, "Remove it, then map the value again from the node you mean.");
  assert.equal(verdictWords({ state: "broken", code: "node_missing" }).text, "The node this reference names is not in this graph any more (deleted, or in another graph).");
});

test("verdictWords: a verdict of the check for a value of a node that the editor cannot judge has the words of the others", () => {
  assert.equal(verdictWords({ state: "unfit", code: "not_a_list", field: "rows", lists: [] }, { node: "Script" }).text, "rows of Script is not a list, so its length cannot be read. It has no list.");
  assert.equal(verdictWords({ state: "unfit", code: "node_no_files", file: "b.md", files: [] }, { node: "Bench" }).text, "Bench cannot return files, so there is no file b.md to read.");
});

test("verdictWords: an output the action does not declare says which and what the action has, and where to declare it", () => {
  const spoken = verdictWords({ state: "unfit", code: "output_missing", field: "nothing", outputs: ["count", "greeting"], placement: "action" }, { node: "Greet #1" });
  assert.equal(spoken.label, "Does not fit");
  assert.equal(spoken.text, "Greet #1 declares no output nothing. Its outputs: count, greeting.");
  assert.equal(spoken.hint, "Declare the output on the Output node of the action, choose a value it declares, or remove this reference.");
  const none = verdictWords({ state: "unfit", code: "output_missing", field: "nothing", outputs: [], placement: "action" }, { node: "Greet #1" });
  assert.equal(none.text, "Greet #1 declares no outputs, so it has no value nothing to read.");
});

test("verdictWords: a pipeline node is told to declare the output on its Complete node", () => {
  const spoken = verdictWords({ state: "unfit", code: "output_missing", field: "x", outputs: ["a"], placement: "pipeline" }, { node: "Called" });
  assert.equal(spoken.hint, "Declare the output on the Complete node of the pipeline, choose a value it declares, or remove this reference.");
});

test("verdictWords: an action that declares no inputs and no outputs leaves no result", () => {
  const spoken = verdictWords({ state: "unfit", code: "placement_no_contract", placement: "action" }, { node: "Greet #1" });
  assert.equal(spoken.text, "Greet #1 declares no inputs and no outputs, so it leaves no result to read.");
  assert.equal(spoken.hint, "Declare the outputs on the Output node of the action, or remove this reference.");
  assert.equal(verdictWords({ state: "unfit", code: "placement_no_contract", placement: "pipeline" }, { node: "Called" }).hint, "Declare the outputs on the Complete node of the pipeline, or remove this reference.");
});

test("a reference in the place of a guard is a row that names the guard and its input where a setting is named (ADR-177 P7)", async () => {
  const { mappingOf: linesOf } = await import("../../openartifact/static/js/editor/mapping-lines-model.js");
  const guards = [{ id: "a1", reader: FETCH, guard: "Health", input_values: { history: `\${node:${GET}.data.log}` } }];
  const [guarded] = linesOf(nodes, guards).lines;
  const details = detailsOf(guarded, nodes, words);
  const row = details.rows.at(-1);
  assert.deepEqual(
    [row.setting, row.where, row.guard, row.removeLabel, row.editLabel],
    [
      "guard “Health”, input history",
      "in Fetch, guard “Health”, input history",
      "Health",
      "Remove ${node:Get comments.data.log} from Fetch, guard “Health”, input history",
      "Edit ${node:Get comments.data.log} in Fetch, guard “Health”, input history: opens the guard's inputs",
    ],
  );
  assert.equal(details.rows[0].guard, undefined, "a setting of the node is no guard's place");
  assert.equal(details.rows[0].where, "in Fetch, setting URL");
});
