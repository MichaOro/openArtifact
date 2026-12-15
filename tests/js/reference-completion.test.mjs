import assert from "node:assert/strict";
import { test } from "node:test";

const { applyCompletion, candidatesFor, filterCandidates, nodeKey, nodeLabel, openReference, suggestionsFor } = await import("../../openartifact/static/js/editor/reference-completion.js");

// what the server says about each kind (the manifests): which kinds leave a result, their data keys and the variables they set
const { readFileSync } = await import("node:fs");
const DESCRIBED = new Map(JSON.parse(readFileSync(new URL("../fixtures/node-types.json", import.meta.url), "utf8")).map((d) => [d.kind, d]));
const kinds = (kind) => DESCRIBED.get(kind);
/** What the list shows of a candidate: its name form when it has one (a node is inserted by its id, ADR-082), else the text itself. */
const shown = (c) => c.label ?? c.insert;

const NODES = [
  { id: "a", kind: "code", name: "Fetch user", config: { sets_variables: "priority\nscore\n\n" } },
  { id: "b", kind: "http", name: "Ping" },
  { id: "c", kind: "trigger", name: "Trigger" },
  { id: "d", kind: "if", name: "Decide" },
  { id: "e", kind: "code", name: "Other", config: { sets_variables: "score" } },
];

test("a node key is the name with other characters as underscores, like the server's", () => {
  assert.equal(nodeKey("Fetch user"), "Fetch_user");
  assert.equal(nodeKey("  a-b_c.d/é "), "a-b_c_d__");
  assert.equal(nodeKey("   "), "_");
});

test("a reference is open after ${ until it is closed or broken", () => {
  assert.deepEqual(openReference("a ${", 4), { start: 2, query: "" });
  assert.deepEqual(openReference("x ${node.Fe", 11), { start: 2, query: "node.Fe" });
  assert.equal(openReference("x ${node.A.output}", 18), null); // closed
  assert.equal(openReference("x ${node. A", 11), null); // white space ends it
  assert.equal(openReference("no reference", 5), null);
  assert.deepEqual(openReference("${a} and ${v", 12), { start: 9, query: "v" }); // the last one counts
  assert.deepEqual(openReference("${x", 3), { start: 0, query: "x" });
  assert.deepEqual(openReference("${abc} tail", 4), { start: 0, query: "ab" }); // the caret decides, not the end of the text
});

test("candidates list the nodes with results, the declared variables once, and secrets only when allowed", () => {
  const all = candidatesFor(NODES, { kinds, exceptId: "d", secrets: ["API_KEY"] });
  const found = all.map(shown);
  assert.deepEqual(found.filter((i) => i.startsWith("(Fetch user)")), ["(Fetch user).output", "(Fetch user).exit_code", "(Fetch user).outcome", "(Fetch user).success", "(Fetch user).reason", "(Fetch user).error_kind", "(Fetch user).attempts", "(Fetch user).duration_ms", "(Fetch user).data."]);
  assert.ok(found.includes("(Ping).output"));
  assert.ok(!found.some((i) => i.startsWith("(Trigger)") || i.startsWith("(Decide)")), "no trigger, not the node itself");
  assert.deepEqual(found.filter((i) => i.startsWith("var.")), ["var.priority", "var.score"]);
  assert.ok(!found.some((i) => i.startsWith("secret:")));
  const withSecrets = candidatesFor(NODES, { kinds, secrets: ["API_KEY"], allowSecrets: true }).map((c) => c.insert);
  assert.ok(withSecrets.includes("secret:API_KEY"));
});

test("a node is listed and inserted by its name (the field shows names, never ids), the id is what is stored (ADR-082 add. 1)", () => {
  const all = candidatesFor(NODES, { kinds });
  const output = all.find((c) => c.label === "(Fetch user).output");
  assert.equal(output.insert, "node:Fetch user.output");
  assert.equal(output.head, "node:Fetch user.");
  assert.equal(output.headLabel, "(Fetch user).");
  const renamed = candidatesFor([{ ...NODES[0], name: "Download" }], { kinds }).find((c) => c.insert === "node:Download.output");
  assert.equal(renamed.label, "(Download).output", "a rename shows at once: the name is only shown, reference-names.js turns it into the id when the field is saved");
});

test("a node of an action that is placed more than once is listed with its number", () => {
  assert.equal(nodeLabel({ name: "Check", definition_name: "Check", placement_number: 2 }), "Check #2");
  assert.equal(nodeLabel({ name: "Check", definition_name: "Check", placement_number: null }), "Check");
  assert.equal(nodeLabel({ name: "Own name" }), "Own name");
});

test("the declared inputs of the graph are offered as input.NAME and a placement with a contract by its outputs (ADR-083)", () => {
  const nodes = [
    { id: "t", kind: "trigger", name: "Trigger", config: { inputs: [{ name: "who", type: "text", required: true, description: "The person" }] } },
    { id: "p1", kind: "action", name: "Greet", definition_name: "Greet", placement_number: 1, definition_id: "d1" },
    { id: "p2", kind: "action", name: "Nothing", definition_name: "Nothing", definition_id: "d2" },
  ];
  const contracts = (node) => (node.definition_id === "d1" ? { outputs: ["greeting", "count"] } : null);
  const all = candidatesFor(nodes, { kinds, contracts });
  assert.deepEqual(all.filter((c) => c.head === "input.").map((c) => c.insert), ["input.who"]);
  const placement = all.filter((c) => c.head === "node:Greet #1.");
  assert.deepEqual(placement.map(shown), ["(Greet #1).outcome", "(Greet #1).success", "(Greet #1).reason", "(Greet #1).error_kind", "(Greet #1).attempts", "(Greet #1).duration_ms", "(Greet #1).data.", "(Greet #1).data.greeting", "(Greet #1).data.count"]);
  assert.ok(!all.some((c) => c.head === "node:Nothing."), "an action without a contract leaves no result to read");
});

test("two nodes with one name are both offered, told apart by #1 and #2 like actions, never by an id (ADR-082 add. 1)", () => {
  const twice = [{ id: "1", kind: "code", name: "Same" }, { id: "2", kind: "http", name: "Same" }];
  const outputs = candidatesFor(twice, { kinds }).filter((c) => c.insert.endsWith(".output"));
  assert.deepEqual(outputs.map((c) => c.insert), ["node:Same #1.output", "node:Same #2.output"]);
});

test("filtering is case-insensitive, prefix matches first, and bounded", () => {
  const all = candidatesFor(NODES, { kinds });
  // everything with an empty text, up to the bound of 40 that the last line of this test asserts: the list grew by the field error_kind of every node (ADR-112)
  assert.equal(filterCandidates(all, "").length, Math.min(all.length, 40));
  const hits = filterCandidates(all, "(ping").map(shown);
  assert.deepEqual(hits.slice(0, 2), ["(Ping).output", "(Ping).exit_code"]);
  assert.deepEqual(filterCandidates(all, "node:Ping.").slice(0, 2).map(shown), ["(Ping).output", "(Ping).exit_code"], "the form with the node: head finds it too");
  const loose = filterCandidates(all, "score").map((c) => c.insert);
  assert.deepEqual(loose, ["var.score"]);
  assert.deepEqual(filterCandidates(all, "zzz"), []);
  const many = Array.from({ length: 100 }, (_, i) => ({ insert: `var.v${i}`, detail: "", complete: true }));
  assert.equal(filterCandidates(many, "var").length, 40);
});

test("a completion replaces what was typed and closes the brace", () => {
  const text = "url/${node.Pi?x=1";
  const reference = openReference(text, 13);
  const candidate = { insert: "node.Ping.output", detail: "", complete: true };
  assert.deepEqual(applyCompletion(text, 13, reference, candidate), { text: "url/${node.Ping.output}?x=1", caret: 23 });
});

test("an existing closing brace is kept once, a data path stays open", () => {
  const text = "${va}";
  const done = applyCompletion(text, 4, openReference(text, 4), { insert: "var.score", detail: "", complete: true });
  assert.deepEqual(done, { text: "${var.score}", caret: 12 });
  const path = applyCompletion("${no", 4, openReference("${no", 4), { insert: "node.A.data.", detail: "", complete: false });
  assert.deepEqual(path, { text: "${node.A.data.", caret: 14 });
});

test("an Edit Fields node offers its result and the variables it sets", async () => {
  const { fieldNames } = await import("../../openartifact/static/js/editor/reference-completion.js");
  assert.deepEqual(fieldNames("a = 1\n var.b=2\nBad = 3\nno equals\n\nc ="), ["a", "b", "c"]);
  assert.deepEqual(fieldNames(null), []);
  const nodes = [
    { id: "s", kind: "set", name: "Prepare", config: { fields: "priority = high\nscore = 3" } },
    { id: "c", kind: "code", name: "Code", config: { sets_variables: "score" } },
  ];
  const inserts = candidatesFor(nodes, { kinds }).map(shown);
  assert.ok(inserts.includes("(Prepare).output"));
  assert.deepEqual(inserts.filter((i) => i.startsWith("var.")), ["var.priority", "var.score"]); // once each
});

test("a name with blanks and a colon stays open while its parenthesis is typed, and a name with a bracket falls back to the key", () => {
  assert.deepEqual(openReference("${(Code: he", 11), { start: 0, query: "(Code: he" });
  assert.deepEqual(openReference("${(Code: hello).da", 18), { start: 0, query: "(Code: hello).da" });
  assert.equal(openReference("${(Code: hello).data x", 22), null); // blanks after the name end it
  assert.equal(openReference("${(Code\nx", 9), null);
  assert.deepEqual(openReference("${node:Fetch user.ou", 20), { start: 0, query: "node:Fetch user.ou" }, "a name with blanks in the node: form stays open");
  assert.equal(openReference("${node:Fetch user.output x", 26), null);
  const odd = candidatesFor([{ id: "1", kind: "code", name: "Say (hi)" }], { kinds }).map(shown);
  assert.ok(odd.includes("node:Say (hi).output"), "a name the list cannot spell in parentheses is shown in the node: form");
});

test("suggestions lead in steps: groups and nodes first, then what is behind the one chosen", () => {
  const all = candidatesFor(NODES, { kinds, secrets: ["API_KEY"], allowSecrets: true, cardFields: [{ name: "repo", label: "repo" }, { name: "date", label: "Date" }] });
  const first = suggestionsFor(all, "").map(shown);
  assert.deepEqual(first, ["card.", "now", "var.", "secret:", "(Fetch user).", "(Ping).", "(Decide).", "(Other)."]);
  assert.deepEqual(suggestionsFor(all, "").filter((c) => c.label).map((c) => c.insert), ["node:Fetch user.", "node:Ping.", "node:Decide.", "node:Other."], "a group is inserted by the name of the node");
  assert.ok(suggestionsFor(all, "").filter((c) => c.insert !== "now").every((c) => c.complete === false), "choosing one goes on to the next step");
  assert.deepEqual(suggestionsFor(all, "card.").map((c) => c.insert), ["card.title", "card.body", "card.text", "card.number", "card.repo", "card.date"]);
  assert.deepEqual(suggestionsFor(all, "card.d").map((c) => c.insert), ["card.date"]);
  assert.deepEqual(suggestionsFor(all, "(Fetch user).").map(shown), ["(Fetch user).output", "(Fetch user).exit_code", "(Fetch user).outcome", "(Fetch user).success", "(Fetch user).reason", "(Fetch user).error_kind", "(Fetch user).attempts", "(Fetch user).duration_ms", "(Fetch user).data."]);
  assert.deepEqual(suggestionsFor(all, "(Fetch user).ou").map(shown), ["(Fetch user).output", "(Fetch user).outcome"]);
  assert.deepEqual(suggestionsFor(all, "node:Fetch user.ou").map(shown), ["(Fetch user).output", "(Fetch user).outcome"], "once the node: head is inserted the same list follows");
  assert.deepEqual(suggestionsFor(all, "var.").map((c) => c.insert), ["var.priority", "var.score"]);
  assert.deepEqual(suggestionsFor(all, "secret:").map((c) => c.insert), ["secret:API_KEY"]);
  assert.deepEqual(suggestionsFor(all, "pin").map(shown), ["(Ping)."], "typing a part of a name finds the node");
  assert.deepEqual(suggestionsFor(all, "zzz"), []);
});

test("a group shows how much is behind it", () => {
  const all = candidatesFor([], { kinds, cardFields: [{ name: "a", label: "A" }, { name: "b", label: "B" }] });
  assert.equal(suggestionsFor(all, "")[0].detail, "Card of this run");
  assert.equal(suggestionsFor(all, "")[0].icon, "card");
  const one = candidatesFor([{ id: "1", kind: "http", name: "Ping" }], { kinds });
  assert.equal(suggestionsFor(one, "").find((c) => c.label === "(Ping).").detail, "HTTP request node");
});

test("every kind the manifests say leaves a result is offered, with no list of kinds in the editor", () => {
  const nodes = ["code", "http", "github", "postgres", "artifact", "set", "agent", "if", "switch", "timer"].map((kind, i) => ({ id: String(i), kind, name: kind }));
  const withResult = candidatesFor(nodes, { kinds }).filter((c) => c.insert.endsWith(".output")).map((c) => c.kind);
  assert.deepEqual(withResult.sort(), ["agent", "artifact", "code", "github", "http", "if", "postgres", "set", "switch", "timer"]);
  // a trigger, an output and a tool leave nothing; a kind nobody described is not offered either
  const ofNodes = (list) => list.filter((c) => c.head !== "card." && !c.leaf); // the card of the run and the time (`now`) are always offered
  const none = candidatesFor([{ id: "t", kind: "trigger", name: "T" }, { id: "o", kind: "output", name: "O" }, { id: "m", kind: "mcp_tool", name: "M" }, { id: "x", kind: "unheard_of", name: "X" }], { kinds });
  assert.deepEqual(ofNodes(none), []);
  assert.deepEqual(ofNodes(candidatesFor(nodes)), [], "without a description of the kinds nothing is assumed");
});

test("a kind offers the keys of data it declares, and the variables it sets come from its manifest", () => {
  const nodes = [
    { id: "a", kind: "artifact", name: "Artifact" },
    { id: "p", kind: "postgres", name: "Postgres" },
    { id: "s", kind: "set", name: "Edit", config: { fields: "score = 3\nvar.tag = x" } },
    { id: "c", kind: "code", name: "Code", config: { sets_variables: "level\n\nowner" } },
  ];
  const inserts = candidatesFor(nodes, { kinds }).map(shown);
  assert.ok(inserts.includes("(Artifact).data.comments"), "the comments of the artifact node");
  assert.ok(inserts.includes("(Postgres).data.rows"));
  for (const variable of ["var.score", "var.tag", "var.level", "var.owner"]) assert.ok(inserts.includes(variable), variable);
});

test("an agent node with an answer format offers its fields as data, other nodes offer none of them (ADR-085)", () => {
  const nodes = [
    { id: "a", kind: "agent", name: "Review" },
    { id: "s", kind: "set", name: "Edit" },
  ];
  const answers = (node) => (node.kind === "agent" ? ["passed", "verdict"] : []);
  const inserts = candidatesFor(nodes, { kinds, answers }).map(shown);
  assert.ok(inserts.includes("(Review).data.passed") && inserts.includes("(Review).data.verdict"));
  assert.ok(inserts.includes("(Review).data.iterations"), "what an agent leaves anyway stays");
  assert.ok(!inserts.some((i) => i.startsWith("(Edit).data.passed")), "only the agent node");
  assert.ok(!candidatesFor(nodes, { kinds }).map(shown).includes("(Review).data.passed"), "without a format nothing is added");
});

test("a data path that is a list is offered three times: the whole list, its number of items and the first item (card #237)", () => {
  const nodes = [{ id: "s", kind: "split_list", name: "Split" }];
  const mine = candidatesFor(nodes, { kinds }).filter((c) => c.insert.includes("data.") && !c.insert.endsWith("data."));
  assert.deepEqual(mine.map(shown), ["(Split).data.items", "(Split).data.items.length", "(Split).data.items.0", "(Split).data.count"], "the list by result_lists of the manifest, count stays one entry");
  assert.deepEqual(mine.map((c) => c.insert).slice(0, 3), ["node:Split.data.items", "node:Split.data.items.length", "node:Split.data.items.0"]);
  assert.ok(mine.slice(0, 3).every((c) => c.complete), "each is a whole reference: the closing brace is added");
  assert.match(mine[2].detail, /item 1 of items \(path \.0; any other number: \.N\)/, "the first item says it counts from 0 and that any number can be typed");
  assert.ok(!mine[3].list, "a path that is no list is a plain entry");
  const typed = filterCandidates(candidatesFor(nodes, { kinds }), "node:Split.data.items.l").map((c) => c.insert);
  assert.deepEqual(typed, ["node:Split.data.items.length"], "typing the path narrows to one entry");
});

test("a field of the answer format of the type list and an output of that type are lists as well, a text field is not (card #237)", () => {
  const nodes = [
    { id: "a", kind: "agent", name: "Pick" },
    { id: "p", kind: "action", name: "Use", definition_name: "Use", definition_id: "d1" },
  ];
  const answers = (node) => (node.kind === "agent" ? [{ name: "paths", type: "list" }, { name: "verdict", type: "text" }, "legacy"] : []);
  const contracts = (node) => (node.definition_id === "d1" ? { outputs: ["files", "title"], lists: ["files"] } : null);
  const inserts = candidatesFor(nodes, { kinds, answers, contracts }).map(shown);
  for (const wanted of ["(Pick).data.paths", "(Pick).data.paths.length", "(Pick).data.paths.0", "(Use).data.files", "(Use).data.files.length", "(Use).data.files.0"]) assert.ok(inserts.includes(wanted), wanted);
  for (const none of ["(Pick).data.verdict.length", "(Pick).data.legacy.0", "(Use).data.title.length"]) assert.ok(!inserts.includes(none), none);
  assert.ok(inserts.includes("(Pick).data.verdict") && inserts.includes("(Pick).data.legacy"), "a plain name (older callers) still works");
});

test("the entries of a list that comes from outside (http, script, agent) carry the hint, those of a data node do not (card #237)", () => {
  const nodes = [
    { id: "a", kind: "agent", name: "Pick" },
    { id: "s", kind: "split_list", name: "Split" },
  ];
  const answers = (node) => (node.kind === "agent" ? [{ name: "paths", type: "list" }] : []);
  const all = candidatesFor(nodes, { kinds, answers });
  assert.ok(all.filter((c) => c.insert.startsWith("node:Pick.data.paths")).every((c) => c.outside === true));
  assert.ok(all.filter((c) => c.insert.startsWith("node:Split.data.items")).every((c) => c.outside === false), "Split List only cuts text that is already in the run");
});

test("the prompt of an agent offers the card, the inputs the AGENT declares and then those of the trigger it does not declare itself, and neither node results, variables nor secrets (card #209)", () => {
  const nodes = [...NODES, { id: "t", kind: "trigger", name: "Start", config: { inputs: [{ name: "who" }] } }];
  const fields = [{ name: "repository", label: "Repository" }];
  const agentInputs = [{ name: "title" }, { name: "body", description: "the text" }];
  const all = candidatesFor(nodes, { kinds, secrets: ["API_KEY"], allowSecrets: true, cardFields: fields, scope: "prompt", agentInputs });
  assert.deepEqual([...new Set(all.map((c) => c.head))].sort(), ["card.", "input."]);
  const found = all.map((c) => c.insert);
  assert.ok(found.includes("card.repository") && found.includes("card.title"));
  assert.deepEqual(found.filter((i) => i.startsWith("input.")), ["input.title", "input.body", "input.who"], "the agent's own first, then the Trigger's (ADR-089 addendum 1)");
  assert.ok(all.find((c) => c.insert === "input.who").detail.startsWith("An input of this graph"));
  assert.ok(all.find((c) => c.insert === "input.title").detail.startsWith("An input of this agent"));
  const clash = candidatesFor([{ id: "t", kind: "trigger", name: "Start", config: { inputs: [{ name: "title" }] } }], { scope: "prompt", agentInputs });
  assert.deepEqual(clash.filter((c) => c.head === "input.").map((c) => c.insert), ["input.title", "input.body"], "the agent's own wins on a clash");
  assert.ok(!found.some((i) => i.startsWith("secret:") || i.startsWith("var.") || i.startsWith("node:")));
  assert.ok(all.find((c) => c.insert === "input.body").detail.endsWith("the text"));
});

test("the group of the inputs in a prompt says that they are the inputs of the agent", () => {
  const all = candidatesFor([], { scope: "prompt", agentInputs: [{ name: "title" }, { name: "body" }] });
  const group = suggestionsFor(all, "input")[0];
  assert.equal(group.insert, "input.");
  assert.match(group.detail, /2 inputs of this agent/);
  const mixed = candidatesFor([{ id: "t", kind: "trigger", name: "Start", config: { inputs: [{ name: "who" }] } }], { scope: "prompt", agentInputs: [{ name: "title" }] });
  assert.match(suggestionsFor(mixed, "input")[0].detail, /2 inputs of this agent and its graph/);
  const graphOnly = candidatesFor([{ id: "t", kind: "trigger", name: "Start", config: { inputs: [{ name: "who" }] } }], {});
  assert.match(suggestionsFor(graphOnly, "input")[0].detail, /1 input of this graph/);
});

test("every group of the list has an icon, drawn from the shared set: card, input, variable, secret and the kind of a node", () => {
  const nodes = [
    { id: "t", kind: "trigger", name: "Start", config: { inputs: [{ name: "who" }] } },
    { id: "a", kind: "code", name: "Fetch user", config: { sets_variables: "score" } },
    { id: "b", kind: "http", name: "Ping" },
    { id: "g", kind: "agent", name: "Writer" },
  ];
  const all = candidatesFor(nodes, { kinds, allowSecrets: true, secrets: ["API_KEY"] });
  const groups = suggestionsFor(all, "");
  assert.ok(groups.length >= 6);
  assert.ok(groups.every((g) => typeof g.icon === "string" && g.icon), `a group without an icon: ${groups.filter((g) => !g.icon).map(shown)}`);
  const iconOf = (insert) => groups.find((g) => g.insert === insert).icon;
  assert.deepEqual([iconOf("card."), iconOf("input."), iconOf("var."), iconOf("secret:")], ["card", "plug", "tag", "key"]);
  assert.equal(iconOf("node:Writer."), kinds("agent").menu_icon, "a node group shows the icon its kind has in the menu and on its card");
  assert.equal(iconOf("node:Ping."), kinds("http").menu_icon);
  assert.notEqual(iconOf("node:Ping."), iconOf("node:Writer."), "the kinds are told apart by their icons");
});

test("the group of a node says what kind it is in the words of the page, with no raw kind key", () => {
  const one = candidatesFor([{ id: "1", kind: "agent", name: "Writer" }], { kinds });
  const detail = suggestionsFor(one, "").find((c) => c.label === "(Writer).").detail;
  assert.equal(detail, `${kinds("agent").label} node`);
});

test("an input the agent takes from the artifact is told apart in the list of a prompt", () => {
  const all = candidatesFor([], { scope: "prompt", agentInputs: [{ name: "title", source: "artifact", part: "title" }, { name: "epic" }] });
  const byName = (name) => all.find((c) => c.insert === `input.${name}`).detail;
  assert.match(byName("title"), /taken from the artifact/);
  assert.doesNotMatch(byName("epic"), /artifact/);
});

test("a node that can return files offers one entry that goes on with the path, a node that cannot offers none (ADR-119)", () => {
  const nodes = [
    { id: "a", kind: "script", name: "Report" },
    { id: "b", kind: "http", name: "Fetch" },
  ];
  const describe = (kind) => ({ produces_result: true, result_data: ["files"], produces_files: kind === "script", label: kind });
  const all = candidatesFor(nodes, { kinds: describe });
  const files = all.filter((c) => c.insert.endsWith("file:"));
  assert.deepEqual(files.map((c) => c.insert), ["node:Report.file:"]);
  assert.equal(files[0].complete, false, "the user goes on typing the path");
  assert.equal(files[0].label, "(Report).file:");
  assert.match(files[0].detail, /instructions meant for a model/, "the entry says that the text of a file is input like any other");
  const typed = "Use ${node:Report.file:out/a.md";
  assert.deepEqual(openReference(typed, typed.length), { start: 4, query: "node:Report.file:out/a.md" }, "a path holds / and . and the reference stays open");
  const done = applyCompletion("${node:Rep", 10, openReference("${node:Rep", 10), files[0]);
  assert.deepEqual(done, { text: "${node:Report.file:", caret: 19 });
});

test("an agent offers the file it leaves under a fixed name as a complete entry, other kinds only the open `file:` (card #434)", () => {
  const nodes = [
    { id: "a", kind: "agent", name: "Report" },
    { id: "b", kind: "script", name: "Code" },
  ];
  const describe = (kind) => ({ produces_result: true, result_data: [], produces_files: kind === "script", result_files: kind === "agent" ? ["output.md"] : [], label: kind });
  const all = candidatesFor(nodes, { kinds: describe });
  const named = all.filter((c) => c.insert.includes(".file:"));
  assert.deepEqual(named.map((c) => c.insert), ["node:Report.file:output.md", "node:Code.file:"]);
  const [agentFile] = named;
  assert.equal(agentFile.complete, true, "the name is whole: the reference can be closed");
  assert.equal(agentFile.label, "(Report).file:output.md");
  assert.match(agentFile.detail, /longer than 4 KiB/, "the entry says when the file exists");
});

test("an agent offers its two prompt files with their own text and the hint that the content comes from outside", () => {
  const nodes = [
    { id: "a", kind: "agent", name: "Report" },
    { id: "b", kind: "script", name: "Code" },
  ];
  const describe = (kind) => ({ produces_result: true, result_data: [], produces_files: kind === "script", result_files: kind === "agent" ? ["output.md", "system_prompt.md", "user_prompt.md"] : [], label: kind });
  const named = candidatesFor(nodes, { kinds: describe }).filter((c) => c.insert.includes(".file:"));
  assert.deepEqual(named.map((c) => c.insert), ["node:Report.file:output.md", "node:Report.file:system_prompt.md", "node:Report.file:user_prompt.md", "node:Code.file:"]);
  const [answer, system, user, code] = named;
  assert.match(answer.detail, /longer than 4 KiB/);
  assert.match(system.detail, /system prompt of the step as it was sent/);
  assert.match(user.detail, /user prompt of the step as it was sent/);
  assert.doesNotMatch(user.detail, /longer than 4 KiB/, "the prompt is there whatever the length of the answer");
  assert.deepEqual([answer, system, user].map((c) => c.outside), [true, true, true], "the files of an agent are content from outside: the hint line shows under the menu");
  assert.equal(code.outside, undefined, "the open `file:` entry of a Code node is not changed here");
  assert.equal(user.complete, true);
  assert.equal(user.label, "(Report).file:user_prompt.md");
  assert.equal(code.complete, false);
});

test("${now} is offered once as a complete entry with the clock icon, after the card and before the variables (card #448)", () => {
  const all = candidatesFor(NODES, { kinds, secrets: ["API_KEY"], allowSecrets: true });
  const entry = all.filter((c) => c.insert === "now");
  assert.equal(entry.length, 1);
  assert.equal(entry[0].complete, true, "nothing follows it: no path, the entry closes the reference");
  assert.ok(entry[0].detail && !entry[0].detail.startsWith("editor."), "the detail is a text of the page, not a key");
  const first = suggestionsFor(all, "");
  assert.deepEqual(first.map((c) => c.insert).slice(0, 3), ["card.", "now", "var."]);
  const listed = first.find((c) => c.insert === "now");
  assert.deepEqual([listed.complete, listed.icon], [true, "clock"]);
  assert.deepEqual(suggestionsFor(all, "no").map((c) => c.insert).slice(0, 1), ["now"], "typing a part of it finds it");
  assert.deepEqual(suggestionsFor(all, "now").map((c) => c.insert), ["now", "now:date"], "once `now` is typed, the date form is offered with it");
  assert.equal(applyCompletion("at ${no", 7, openReference("at ${no", 7), listed).text, "at ${now}", "the choice closes the brace");
});

test("a prompt of an agent does not offer ${now}: it takes the card and the inputs only, the time goes in through an input (card #448)", () => {
  const all = candidatesFor([], { scope: "prompt", agentInputs: [{ name: "title" }] });
  assert.equal(all.some((c) => c.insert === "now"), false);
});

test("in an action for guards the suggestions offer the guard values as a group of their own before the variables, and as variables once var. is typed", () => {
  const values = [
    { name: "guard_runs", type: "number", text: "Rounds of the scope", when: "" },
    { name: "guard_agent_turns", type: "number", text: "Agent rounds", when: "only once an agent did something" },
  ];
  const all = candidatesFor(NODES, { kinds, guardValues: values });
  const runs = all.find((c) => c.insert === "var.guard_runs");
  assert.deepEqual([runs.head, runs.valueType, runs.complete, runs.detail], ["var.guard_", "number", true, "Rounds of the scope"]);
  assert.equal(all.find((c) => c.insert === "var.guard_agent_turns").detail, "Agent rounds (only once an agent did something)");
  const groups = suggestionsFor(all, "").map((c) => c.insert);
  assert.ok(groups.indexOf("var.guard_") >= 0 && groups.indexOf("var.guard_") < groups.indexOf("var."), groups.join(", "));
  const group = suggestionsFor(all, "").find((c) => c.insert === "var.guard_");
  assert.deepEqual([group.detail, group.icon], ["2 guard values", "shield"]);
  assert.deepEqual(suggestionsFor(all, "var.").map((c) => c.insert), ["var.guard_runs", "var.guard_agent_turns", "var.priority", "var.score"]);
  assert.deepEqual(suggestionsFor(all, "var.guard_a").map((c) => c.insert), ["var.guard_agent_turns"]);
  assert.deepEqual(suggestionsFor(all, "var.sc").map((c) => c.insert), ["var.score"]);
  // a prompt takes no variable: no guard value either; and without the option (any other graph) there is none
  assert.ok(!candidatesFor(NODES, { kinds, guardValues: values, scope: "prompt" }).some((c) => c.insert.startsWith("var.")));
  assert.ok(!candidatesFor(NODES, { kinds }).some((c) => c.head === "var.guard_"));
});

test("the suggestions of a guard's place off a node offer no input and no loop of an action, everything else as a node setting (ADR-177 §5.6)", () => {
  const nodes = [...NODES.slice(0, 2), { id: "c", kind: "trigger", name: "Trigger", config: { inputs: [{ name: "topic", type: "text" }] } }];
  const options = { kinds, loopNames: ["item", "index"] };
  const everywhere = candidatesFor(nodes, { ...options, scope: "all" }).map((c) => c.insert);
  assert.ok(everywhere.includes("input.topic") && everywhere.includes("loop.item"), "a node's field offers them");
  const guarded = candidatesFor(nodes, { ...options, scope: "guard" }).map((c) => c.insert);
  assert.ok(!guarded.some((insert) => insert.startsWith("input.") || insert.startsWith("loop.")), guarded.join(", "));
  assert.deepEqual(
    guarded,
    everywhere.filter((insert) => !insert.startsWith("input.") && !insert.startsWith("loop.")),
    "the rest is the same list in the same order",
  );
});

test("${now:date} is offered only once `now` is being typed, so the first list stays the same; the pattern form is named in the help", () => {
  const all = candidatesFor(NODES, { kinds, secrets: ["API_KEY"], allowSecrets: true });
  assert.equal(all.filter((c) => c.insert === "now:date").length, 1);
  assert.ok(!suggestionsFor(all, "").some((c) => c.insert === "now:date"), "not in the first list");
  assert.ok(!suggestionsFor(all, "ca").some((c) => c.insert === "now:date"));
  assert.deepEqual(suggestionsFor(all, "now").map((c) => c.insert), ["now", "now:date"]);
  const date = suggestionsFor(all, "now:").find((c) => c.insert === "now:date");
  assert.equal(date.complete, true);
  assert.ok(all.find((c) => c.insert === "now").detail.includes("${now:%Y%m%d_%H%M%S}"), "the help names the pattern form");
});
