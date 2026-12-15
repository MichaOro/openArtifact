import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { heldTextsOf, mappingOf, occurrencesOf, referencesOf } from "../../openartifact/static/js/editor/mapping-lines-model.js";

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

// ── where a reference sits (the read part of what a later step writes to) ──

for (const spec of FIXTURE.cases) {
  test(`the span of every reference cuts out exactly the reference: ${spec.name}`, () => {
    const found = referencesOf(spec.text);
    assert.equal(found.length, spec.refs.length);
    for (const { shown, index } of found) assert.equal(spec.text.slice(index, index + shown.length), shown);
    // in the middle of other text, and twice: the spans are the places of the two, not of the first one twice
    const text = `before ${spec.text} between ${spec.text} after`;
    const all = referencesOf(text);
    assert.equal(all.length, spec.refs.length * 2);
    for (const { shown, index } of all) assert.equal(text.slice(index, index + shown.length), shown);
    assert.equal(new Set(all.map((r) => r.index)).size, all.length);
  });

  test(`the span of a reference in a node's setting cuts it out of the text it was read from: ${spec.name}`, () => {
    // the grammar cases name the ids 1111.. and 2222..: make nodes with them, so that the references that name a node count
    const ids = [...new Set(spec.text.match(/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/g) ?? [])];
    const source = ids.map((id) => node(id, `Source ${id.slice(0, 2)}`));
    const reader = node(ID(5), "Reader", { text: `a ${spec.text} b` });
    for (const found of occurrencesOf(graph(...source, reader))) {
      const text = reader.config.text;
      assert.deepEqual(found.path, []);
      assert.equal(text.slice(found.span[0], found.span[1]), found.shown);
      assert.equal(found.span[1] - found.span[0], found.shown.length);
    }
  });
}

test("an occurrence says which node reads it, in which setting and where in the value, and which line it belongs to", () => {
  const tree = { type: "group", items: [{ left: "x", right: `<\${node:${BODY}.data.y}>` }, { left: `\${node:${BODY}.output}`, right: "" }] };
  const nodes = graph(node(BODY, "Body"), node(AGENT, "Agent", { prompt: "plain", inputs: `who = \${node:${BODY}.data.name}`, rows: [{ value: `\${node:${BODY}.outcome}` }], conditions: tree }));
  const found = occurrencesOf(nodes).map((o) => [o.key, o.path, o.from, o.reader, o.lineId, o.shown]);
  assert.deepEqual(found, [
    ["inputs", [], BODY, AGENT, `${BODY}>${AGENT}`, `\${node:${BODY}.data.name}`],
    ["rows", [0, "value"], BODY, AGENT, `${BODY}>${AGENT}`, `\${node:${BODY}.outcome}`],
    ["conditions", ["items", 0, "right"], BODY, AGENT, `${BODY}>${AGENT}`, `\${node:${BODY}.data.y}`],
    ["conditions", ["items", 1, "left"], BODY, AGENT, `${BODY}>${AGENT}`, `\${node:${BODY}.output}`],
  ]);
});

test("two equal references in one text are two occurrences with two places", () => {
  const text = `\${node:${BODY}.output} and \${node:${BODY}.output}`;
  const found = occurrencesOf(graph(node(BODY, "Body"), node(AGENT, "Agent", { text })));
  assert.equal(found.length, 2);
  assert.notEqual(found[0].span[0], found[1].span[0]);
  for (const o of found) assert.equal(text.slice(...o.span), o.shown);
});

test("only a reference that makes a line is an occurrence: not a card, not a node that is gone, not the node itself, not an ambiguous name", () => {
  const text = `\${card.title} \${node:${ID(9)}.output} \${node:${AGENT}.output} \${(Twin).output} \${node:Body.output}`;
  const nodes = graph(node(BODY, "Twin"), node(CODE, "Twin"), node(AGENT, "Agent", { text }));
  assert.deepEqual(occurrencesOf(nodes), []);
});

test("a line lists its occurrences, so that the details can say where each reference sits", () => {
  const { lines } = mappingOf(graph(node(BODY, "Body"), node(AGENT, "Agent", { a: `\${node:${BODY}.data.x}`, b: `\${node:${BODY}.data.x}` })));
  assert.equal(lines.length, 1);
  assert.deepEqual(lines[0].references, [`\${node:${BODY}.data.x}`]); // as before: without repeats
  assert.deepEqual(lines[0].occurrences.map((o) => o.key), ["a", "b"]); // each place is one
});

test("a key that starts with an underscore is no setting: its texts make no line and no occurrence", () => {
  const config = { _mock: { output: `\${node:${BODY}.output}` }, _cases: [{ who: `\${node:${BODY}.output}` }], text: "plain" };
  const nodes = graph(node(BODY, "Body"), node(AGENT, "Agent", config));
  assert.deepEqual(mappingOf(nodes).lines, []);
  assert.deepEqual(occurrencesOf(nodes), []);
  const kept = mappingOf(graph(node(BODY, "Body"), node(AGENT, "Agent", { ...config, text: `\${node:${BODY}.output}` })));
  assert.deepEqual(kept.lines[0].occurrences.map((o) => o.key), ["text"]);
});

// ── the places of guards (ADR-177 P7): what a guard attached to a node gives the inputs of its action is read as a text that node holds ──

const ATTACHMENT = "a1b2c3d4-0000-4000-8000-000000000001";
const place = (reader, values, guard = "Health", id = ATTACHMENT) => ({ id, reader, guard, input_values: values });

test("a reference in the place of a guard is a line from the node it names to the node the guard watches, marked with the guard and its input", () => {
  const nodes = graph(node(BODY, "Body"), node(AGENT, "Agent"));
  const { lines } = mappingOf(nodes, [place(AGENT, { history: `\${node:${BODY}.data.log}` })]);
  assert.equal(lines.length, 1);
  assert.deepEqual({ id: lines[0].id, from: lines[0].from, to: lines[0].to, label: lines[0].label }, { id: `${BODY}>${AGENT}`, from: BODY, to: AGENT, label: "log" });
  const [occurrence] = lines[0].occurrences;
  assert.deepEqual(
    { key: occurrence.key, path: occurrence.path, span: occurrence.span, guard: occurrence.guard },
    { key: `guard:${ATTACHMENT}`, path: ["history"], span: [0, `\${node:${BODY}.data.log}`.length], guard: { attachmentId: ATTACHMENT, name: "Health", input: "history" } },
  );
});

test("the place of a guard and a setting of the node it watches that name the same node are one line: the setting first, then the guard's input", () => {
  const nodes = graph(node(BODY, "Body"), node(AGENT, "Agent", { prompt: `\${node:${BODY}.output}` }));
  const { lines } = mappingOf(nodes, [place(AGENT, { history: `Log: \${node:${BODY}.data.log}` })]);
  assert.equal(lines.length, 1, "no second line system: the same line, from the same node to the same card");
  assert.deepEqual(lines[0].occurrences.map((o) => [o.key, o.guard?.input ?? null]), [["prompt", null], [`guard:${ATTACHMENT}`, "history"]]);
  assert.equal(lines[0].label, "output, log");
});

test("a guard's place makes no line for what names no node, for a node the graph does not have, or for a node it does not watch", () => {
  const nodes = graph(node(BODY, "Body"), node(AGENT, "Agent"));
  const values = { history: `\${card.title} \${input.rounds} \${loop.item} \${var.x}`, rounds: "5", gone: `\${node:${ID(9)}.output}` };
  assert.deepEqual(occurrencesOf(nodes, [place(AGENT, values)]), [], "fixed values and the sources that are no node make no line; a node that is gone neither (it is broken, not drawn)");
  assert.deepEqual(occurrencesOf(nodes, [place(ID(8), { history: `\${node:${BODY}.output}` })]), [], "the guard watches no node of the graph");
  assert.deepEqual(occurrencesOf(nodes, [place(BODY, { history: `\${node:${BODY}.output}` })]), [], "a guard's action reading the node it watches is no line to itself");
});

test("the texts a node holds are its settings and then the inputs of the guards that watch it, each with where it sits", () => {
  const reader = node(AGENT, "Agent", { prompt: "Hi" });
  const held = heldTextsOf(reader, [place(AGENT, { history: "a", rounds: "5" }), place(BODY, { history: "other node" }, "Other", "x")]);
  assert.deepEqual(held.map(({ key, path, text }) => [key, path, text]), [["prompt", [], "Hi"], [`guard:${ATTACHMENT}`, ["history"], "a"], [`guard:${ATTACHMENT}`, ["rounds"], "5"]]);
  assert.deepEqual(heldTextsOf(reader).map((each) => each.key), ["prompt"], "without guards: the settings alone, as before");
});

// ── the declared inputs of the Trigger are sources (`${input.NAME}`, ADR-083) ──
const TRIGGER = ID(5);
const trigger = (inputs = [{ name: "who", type: "text" }]) => node(TRIGGER, "Trigger", { inputs }, "trigger");

test("an input of the Trigger is a line from the Trigger to the node that holds it, labelled with the input's name; the stored text stays `${input.NAME}`", () => {
  const { lines } = mappingOf(graph(trigger(), node(AGENT, "Agent", { text: "Hello ${input.who}" })));
  assert.equal(lines.length, 1);
  assert.deepEqual({ from: lines[0].from, to: lines[0].to, label: lines[0].label, references: lines[0].references }, { from: TRIGGER, to: AGENT, label: "who", references: ["${input.who}"] });
});

test("a name the Trigger does not declare any more still makes its line (the verdict says it does not fit); a graph without a Trigger has no source, so no line", () => {
  assert.equal(mappingOf(graph(trigger([]), node(AGENT, "Agent", { text: "${input.gone}" }))).lines.length, 1);
  assert.deepEqual(mappingOf(graph(node(AGENT, "Agent", { text: "${input.who}" }))).lines, []);
});

test("a typed input is drawn in every setting, prompts included, as a typed node reference is", () => {
  const nodes = graph(trigger(), node(AGENT, "Agent", { user_prompt: "${input.who}", system_prompt: "${input.who}", inputs: "name = ${input.who}" }, "agent"));
  assert.deepEqual(occurrencesOf(nodes).map((o) => o.key), ["user_prompt", "system_prompt", "inputs"]);
  assert.equal(mappingOf(nodes).lines.length, 1, "one line from the Trigger to the agent");
});

test("a time format `${now:...}` is a reference of its own kind with no node as source and does not confuse the next reference", () => {
  const found = referencesOf("${now:date} ${now:%H:%M:%S} ${card.title}");
  assert.deepEqual(found.map((f) => f.ref?.kind), ["now", "now", "card"]);
});
