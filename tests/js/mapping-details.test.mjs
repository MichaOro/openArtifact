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
