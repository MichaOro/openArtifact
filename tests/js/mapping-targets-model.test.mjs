import test from "node:test";
import assert from "node:assert/strict";
import { filterPlaces, placesOf } from "../../openartifact/static/js/editor/mapping-targets-model.js";

// Where a mapping can go in a node (editor/mapping-targets-model.js): a place is a setting whose text takes references, decided by the type of the setting and its `references`
// flag, never by the name of a kind. What is made of rows or of parts is said to be mapped in the node window; a prompt, code and every other type are no place.
const setting = (key, extra = {}) => ({ key, label: key.toUpperCase(), type: "text", stored_in: "config", default: "", references: "context", section: "definition", level: "core", max_length: 500, ...extra });
const node = (config = {}) => ({ id: "n1", kind: "any", name: "N", config });
const keys = (found) => found.places.map((place) => place.key);

test("a text or a lines setting that takes references is a place, in the order of the settings", () => {
  const found = placesOf(node(), [setting("url", { references: "all" }), setting("body", { type: "lines", max_length: 100000 }), setting("name", { references: null })]);
  assert.deepEqual(keys(found), ["url", "body"]);
  assert.equal(found.reason, null);
  assert.deepEqual(found.places.map((place) => [place.multiline, place.maxLength]), [[false, 500], [true, 100000]]);
});

test("a place says whether it is empty or has text, from what the node stores or else the default of the setting", () => {
  const settings = [setting("a"), setting("b", { default: "from the default" }), setting("c")];
  const found = placesOf(node({ a: "  ", c: "text" }), settings);
  assert.deepEqual(found.places.map((place) => [place.key, place.state, place.text]), [["a", "empty", "  "], ["b", "text", "from the default"], ["c", "text", "text"]]);
});

test("a prompt of an agent is no place; a node with prompts only says so", () => {
  const found = placesOf(node(), [setting("system_prompt", { type: "lines", references: "prompt" })]);
  assert.deepEqual([found.places, found.reason], [[], "prompt"]);
});

test("code is no place, whatever its flag, and a node whose only text is code says so", () => {
  const found = placesOf(node(), [setting("json", { type: "code", references: "context" })]);
  assert.deepEqual([found.places, found.reason], [[], "code"]);
  assert.equal(placesOf(node(), [setting("code", { type: "code", references: null })]).reason, "none"); // code that takes no references is nothing to talk about
});

test("every other type takes no reference", () => {
  const types = ["select", "integer", "number", "size", "switch", "credential", "retry", "sources"];
  const found = placesOf(node(), types.map((type) => setting(`s_${type}`, { type })));
  assert.deepEqual([found.places, found.elsewhere, found.reason], [[], [], "none"]);
});

test("a setting of rows that has no row to map into yet is listed apart, and a node that has only those says so", () => {
  const settings = [
    setting("changes", { type: "changes", changes: [{ key: "title", label: "Set title", value: true, field: false }] }),
    setting("inputs", { type: "lines" }),
    setting("answer_format", { type: "fields", references: null }), // fields with no value: nothing takes a reference
  ];
  const found = placesOf(node(), settings);
  assert.deepEqual(found.places, []);
  assert.deepEqual(found.elsewhere.map((s) => s.key), ["changes", "inputs"]);
  assert.equal(found.reason, "rows");
});

test("a node with places and a setting of rows that has none yet has both: the places are usable and the rest is listed", () => {
  const found = placesOf(node(), [setting("inputs", { type: "lines" }), setting("repo")]);
  assert.deepEqual(keys(found), ["repo"]);
  assert.deepEqual(found.elsewhere.map((s) => s.key), ["inputs"]);
  assert.equal(found.reason, null);
});

test("a setting that is not shown for the node is not a place (the value of another setting decides)", () => {
  const settings = [setting("mode", { type: "select", references: null, default: "a" }), setting("one", { shown_when: { setting: "mode", values: ["a"] } }), setting("two", { shown_when: { setting: "mode", values: ["b"] } })];
  assert.deepEqual(keys(placesOf(node(), settings)), ["one"]);
  assert.deepEqual(keys(placesOf(node({ mode: "b" }), settings)), ["two"]);
});

test("a setting that is stored outside the config is no place", () => {
  assert.deepEqual(placesOf(node(), [setting("name", { stored_in: "column" })]).reason, "none");
});

test("a setting that takes its text from another definition and has none of its own cannot take a reference: appending to what shows would overwrite it", () => {
  const settings = [setting("repo", { inherits: "agent" })];
  const found = placesOf(node(), settings);
  assert.deepEqual([keys(found), found.places[0].disabled, found.reason], [["repo"], "inherited", "inherited"]);
  const own = placesOf(node({ repo: "owner/name" }), settings);
  assert.deepEqual([own.places[0].disabled, own.reason], [null, null]);
});

test("a stored value that is no text is shown as not readable and takes nothing", () => {
  const found = placesOf(node({ url: { not: "text" } }), [setting("url")]);
  assert.deepEqual([found.places[0].disabled, found.places[0].text, found.reason], ["not_text", "", "inherited"]);
});

test("the search finds a place by its label, its key or its help, every word", () => {
  const places = placesOf(node(), [setting("url", { label: "URL", help: "The address to call" }), setting("body", { label: "Body", help: "What is sent" })]).places;
  assert.deepEqual(filterPlaces(places, "address").map((p) => p.key), ["url"]);
  assert.deepEqual(filterPlaces(places, "BODY sent").map((p) => p.key), ["body"]);
  assert.deepEqual(filterPlaces(places, "body address"), []);
  assert.equal(filterPlaces(places, "  ").length, 2);
});

// The same rules on the descriptions the server gives of the real kinds (tests/fixtures/node-types.json): what a user can map into, kind by kind.
const { readFileSync } = await import("node:fs");
const DESCRIBED = new Map(JSON.parse(readFileSync(new URL("../fixtures/node-types.json", import.meta.url), "utf8")).map((d) => [d.kind, d]));
const real = (kind, config = {}, options = {}) => placesOf({ id: "x", kind, name: kind, config }, DESCRIBED.get(kind).settings, options);

test("the places of the real kinds follow from the type and the flag of their settings", () => {
  assert.deepEqual(keys(real("http")), ["url", "headers", "body"]);
  assert.deepEqual(keys(real("switch")), ["rules", "rules"]); // the default rule has one condition: its two texts
  assert.deepEqual(keys(real("for_each")).slice(0, 2), ["list", "collect"]);
  assert.deepEqual(keys(real("sqlite")), ["values"]); // the query is code
  assert.deepEqual(keys(real("workbench", { operation: "Add" })), ["file_name", "source"]);
  assert.deepEqual(keys(real("workbench")), []); // List takes no file name: what is not shown is no place
  assert.deepEqual(keys(real("artifact", { operation: "Add comment" })), ["text"]);
  assert.deepEqual(keys(real("github", { operation: "Create comment" })), ["repository", "number", "comment"]);
});

test("an Edit Fields node maps into its Markdown text, into a row of its fields or into a new one; the JSON text is code and no place", () => {
  const found = real("set", { mode: "markdown" });
  assert.deepEqual(keys(found), ["markdown"]);
  const rows = real("set", { mode: "mapping", fields: "priority = high\nlimit: number = 3" });
  assert.deepEqual(rows.places.map((p) => [p.id, p.kind, p.label, p.state]), [["fields#priority", "row", "priority", "text"], ["fields#limit", "row", "limit", "text"], ["fields#+", "new_row", "Fields", "empty"]]);
  assert.equal(rows.reason, null);
  const none = real("set", { mode: "mapping" });
  assert.deepEqual(none.places.map((p) => [p.id, p.kind]), [["fields#+", "new_row"]]); // a new Edit Fields node has no row: a new one is the place
  const json = real("set", { mode: "json" });
  assert.deepEqual([keys(json), json.reason], [[], "code"]);
});

test("an Agent maps into the inputs its agent declares, one place for each, and not into one the artifact fixes", () => {
  const inputs = [{ name: "ticket", type: "text", description: "The ticket to answer" }, { name: "card", source: "artifact", part: "body" }, { name: "tone", type: "text" }];
  const found = real("agent", { repo: "o/r", inputs: "tone = formal" }, { agentInputs: inputs });
  const own = found.places.filter((p) => p.key === "inputs");
  assert.deepEqual(own.map((p) => [p.id, p.kind, p.dialect, p.rowName, p.label, p.group, p.state, p.text, p.help]), [
    ["inputs#ticket", "row", "input", "ticket", "ticket", "Inputs", "empty", "", "The ticket to answer"],
    ["inputs#tone", "row", "input", "tone", "tone", "Inputs", "text", "formal", ""],
  ]);
  assert.equal(found.reason, null);
  const bare = real("agent", { repo: "o/r" }); // no agent chosen, or one that declares no input: nothing to map into in the inputs, which the node window then says
  assert.deepEqual([bare.places.map((p) => p.key), bare.elsewhere.map((s) => s.key), bare.reason], [["repo", "base", "branch", "target"], ["inputs"], null]);
  assert.equal(real("agent", { repo: "o/r" }, { agentInputs: [{ name: "card", source: "artifact" }] }).elsewhere.length, 1); // an agent that takes only the artifact has no row either
});

test("an Agent takes the inputs while it takes its repository from the agent: the repository place is not usable, the inputs are", () => {
  const found = real("agent", {}, { agentInputs: [{ name: "ticket", type: "text" }] });
  assert.deepEqual(found.places.map((p) => [p.key, p.disabled]), [["inputs", null], ["repo", "inherited"], ["base", "inherited"], ["branch", "inherited"], ["target", "inherited"]]);
  assert.equal(found.reason, null);
  assert.equal(real("agent").reason, "inherited"); // with no input to map into the agent's own settings are what is left
});

test("an If node has two places for each condition, in the order of the tree, and the right one is not a place for an operator that compares nothing on the right", () => {
  const tree = { type: "group", mode: "all", items: [{ type: "condition", value_type: "string", operator: "equals", left: "a", right: "" }, { type: "group", mode: "any", items: [{ type: "condition", value_type: "string", operator: "is empty", left: "", right: "" }] }] };
  const found = real("if", { conditions: tree });
  assert.deepEqual(found.places.map((p) => [p.id, p.path, p.state, p.disabled]), [
    ["conditions#items.0.left", ["items", 0, "left"], "text", null],
    ["conditions#items.0.right", ["items", 0, "right"], "empty", null],
    ["conditions#items.1.items.0.left", ["items", 1, "items", 0, "left"], "empty", null],
    ["conditions#items.1.items.0.right", ["items", 1, "items", 0, "right"], "empty", "unary"],
  ]);
  assert.deepEqual(found.places.map((p) => [p.kind, p.group, p.multiline, p.maxLength]), Array(4).fill(["path", "Conditions", false, 500]));
  assert.deepEqual(found.places.map((p) => p.label), ["Condition 1: left value", "Condition 1: right value", "Condition 2: left value", "Condition 2: right value"]);
  assert.equal(found.reason, null);
});

test("a Switch has the places of the conditions of each of its rules, named by the rule, and the path leads through the list", () => {
  const holds = (left, operator, right = "") => ({ type: "group", mode: "all", items: [{ type: "condition", value_type: "string", operator, left, right }] });
  const rules = [
    { id: "r1", name: "Gold", conditions: holds("${var.tier}", "equals", "gold") },
    { id: "r2", name: "", conditions: holds("x", "is empty") },
  ];
  const found = real("switch", { rules });
  assert.deepEqual(found.places.map((p) => [p.id, p.path, p.state, p.disabled]), [
    ["rules#0.conditions.items.0.left", [0, "conditions", "items", 0, "left"], "text", null],
    ["rules#0.conditions.items.0.right", [0, "conditions", "items", 0, "right"], "text", null],
    ["rules#1.conditions.items.0.left", [1, "conditions", "items", 0, "left"], "text", null],
    ["rules#1.conditions.items.0.right", [1, "conditions", "items", 0, "right"], "empty", "unary"],
  ]);
  assert.deepEqual(found.places.map((p) => p.label), ["Rule 1 (Gold), condition 1: left value", "Rule 1 (Gold), condition 1: right value", "Rule 2, condition 1: left value", "Rule 2, condition 1: right value"]);
  assert.deepEqual(found.places.map((p) => p.group), Array(4).fill("Rules"));
  assert.equal(found.reason, null);
});

test("a new If node, which stores nothing, offers the places of the default condition", () => {
  const found = real("if");
  assert.deepEqual(found.places.map((p) => [p.id, p.state, p.disabled]), [["conditions#items.0.left", "empty", null], ["conditions#items.0.right", "empty", null]]);
});

test("an Artifact node maps into the value of each row of its changes that takes one, not into the field name or a change that has no value", () => {
  const changes = [{ change: "state", value: "" }, { change: "field", field: "priority", value: "high" }, { change: "pin" }, { change: "add_label", value: "bug" }];
  const found = real("artifact", { operation: "Update artifact", changes });
  assert.deepEqual(found.places.filter((p) => p.key === "changes").map((p) => [p.id, p.path, p.label, p.state]), [
    ["changes#0", [0, "value"], "1. Set state", "empty"],
    ["changes#1", [1, "value"], "2. Set field: priority", "text"],
    ["changes#3", [3, "value"], "4. Add label", "text"],
  ]);
  const own = found.places.find((p) => p.key === "changes");
  assert.deepEqual([own.kind, own.group, own.multiline, own.names], ["path", "Changes", false, null]);
  const empty = real("artifact", { operation: "Update artifact" });
  assert.deepEqual(empty.elsewhere.map((s) => s.key), ["changes"]); // a row is added in the node window: mapping adds none
});

test("an Output node maps into the value of each of its fields and offers a new field, which is the only place of one that has none", () => {
  const outputs = [{ name: "review", type: "text", required: false, description: "The review", value: "x" }, { name: "score", type: "number", required: false, description: "" }];
  const found = real("output", { outputs });
  assert.deepEqual(found.places.map((p) => [p.id, p.kind, p.label, p.state, p.disabled]), [
    ["outputs#review", "path", "review", "text", null],
    ["outputs#score", "path", "score", "empty", null],
    ["outputs#+", "new_field", "Outputs", "empty", null],
  ]);
  assert.deepEqual(found.places[0].path, [0, "value"]);
  assert.equal(found.places[0].help, "The review");
  assert.deepEqual(found.places[2].create, { max: 32, limit: 30 });
  assert.equal(found.reason, null);
  assert.deepEqual(real("output").places.map((p) => [p.id, p.kind]), [["outputs#+", "new_field"]]);
});

test("an Output node with 30 fields offers no new one and says why, the fields it has stay places", () => {
  const outputs = Array.from({ length: 30 }, (_, i) => ({ name: `f${i}`, type: "text", required: false, description: "", value: "" }));
  const found = real("output", { outputs });
  assert.equal(found.places.length, 31);
  assert.deepEqual([found.places.at(-1).kind, found.places.at(-1).disabled], ["new_field", "full"]);
  assert.equal(found.places.filter((p) => !p.disabled).length, 30);
});

test("a Code node maps a file into its input files: one place, a new line, that takes a file and nothing else", () => {
  const found = real("script", { input_files: "${node:x.file:a.md}" });
  const files = found.places.filter((p) => p.key === "input_files");
  assert.deepEqual(files.map((p) => [p.id, p.kind, p.dialect, p.accepts, p.state, p.maxLength, p.group, p.words]), [["input_files#+", "files", "file", "file", "text", 10000, "Input files", "Input files"]]);
  assert.equal(real("script").places.find((p) => p.key === "input_files").state, "empty");
});

test("the places of a place that is not a file take no accept, and a plain place has no kind of its own beyond text", () => {
  const url = real("http").places[0];
  assert.deepEqual([url.kind, url.accepts, url.group, url.words], ["text", null, null, "URL"]);
});

test("a place says in words where it is, for the notice of a change: the setting and the part", () => {
  const rows = real("set", { mode: "mapping", fields: "priority = high" }).places;
  assert.deepEqual(rows.map((p) => p.words), ["Fields: priority", "Fields"]);
  assert.equal(real("if").places[1].words, "Conditions: Condition 1: right value");
});

test("a node that takes no reference says why: the others take none, Execute Command only has code, a kind of rows with none yet says so", () => {
  for (const kind of ["trigger", "timer", "stage", "context", "http_tool"]) assert.deepEqual([kind, real(kind).places.length, real(kind).reason === null], [kind, 0, false]);
  assert.equal(real("code").reason, "none"); // its code is stored as it is, no ${...}
  assert.equal(real("artifact", { operation: "Update artifact" }).reason, "rows");
});

test("every plain place of a real kind is a text or lines setting that takes references and has a limit", () => {
  for (const [kind, described] of DESCRIBED) {
    const byKey = new Map(described.settings.map((s) => [s.key, s]));
    for (const place of real(kind).places.filter((p) => p.kind === "text")) {
      const own = byKey.get(place.key);
      assert.ok(["text", "lines"].includes(own.type) && ["context", "all"].includes(own.references), `${kind}.${place.key}`);
      assert.ok(Number.isInteger(place.maxLength) && place.maxLength > 0, `${kind}.${place.key} has a limit`);
    }
  }
});

test("every place of a real kind has an id of its own, within its node, and a way to write it", () => {
  for (const kind of DESCRIBED.keys()) {
    const found = real(kind, {}, { agentInputs: [{ name: "a", type: "text" }] }).places;
    assert.equal(new Set(found.map((p) => p.id)).size, found.length, kind);
    for (const place of found) assert.ok(["text", "row", "new_row", "files", "path", "new_field"].includes(place.kind), `${kind}.${place.id}`);
    for (const place of found.filter((p) => p.kind === "path")) assert.ok(Array.isArray(place.path) && place.path.length, `${kind}.${place.id}`);
  }
});

const INPUTS = [{ name: "ticket", description: "The ticket to answer", required: true }, { name: "tone", description: "", default: "formal" }];

test("an action or pipeline node has a place for each input its definition declares, on the stored object by the name of the input", () => {
  const found = real("action", { input_values: { tone: "formal" } }, { inputs: INPUTS });
  assert.deepEqual(found.places.map((p) => [p.id, p.key, p.kind, p.path, p.label, p.group, p.words, p.help, p.maxLength, p.state, p.text, p.disabled]), [
    ["input_values#ticket", "input_values", "path", ["ticket"], "ticket", "Inputs", "Inputs: ticket", "The ticket to answer", 100000, "empty", "", null],
    ["input_values#tone", "input_values", "path", ["tone"], "tone", "Inputs", "Inputs: tone", "", 100000, "text", "formal", null],
  ]);
  assert.deepEqual([found.elsewhere, found.reason], [[], null]);
  assert.deepEqual(real("pipeline", {}, { inputs: INPUTS }).places.map((p) => p.id), ["input_values#ticket", "input_values#tone"]);
  // a place holds the stored object: a node that stores nothing yet holds the default of the setting, an empty object
  assert.deepEqual(real("action", {}, { inputs: INPUTS }).places[0].value, {});
});

test("a node that declares no inputs, or has no definition, has no place and says it declares none", () => {
  for (const inputs of [undefined, [], [{ description: "no name" }]]) {
    const found = real("action", { input_values: { old: "x" } }, inputs === undefined ? {} : { inputs });
    assert.deepEqual([found.places, found.elsewhere, found.reason], [[], [], "inputs"], JSON.stringify(inputs));
  }
  // a node that has a text place besides keeps it
  const both = placesOf(node(), [setting("url", { references: "all" }), setting("input_values", { type: "mapping", references: null, label: "Inputs" })]);
  assert.deepEqual([keys(both), both.reason], [["url"], null]);
  // rows that wait for a row are told apart from it: that reason stays what it was
  const rows = placesOf(node(), [setting("inputs", { type: "lines" }), setting("input_values", { type: "mapping", references: null })]);
  assert.equal(rows.reason, "rows");
});

test("an input whose stored value is no text takes nothing; a stored object that is no object takes nothing at all", () => {
  const found = real("action", { input_values: { ticket: 5 } }, { inputs: INPUTS });
  assert.deepEqual(found.places.map((p) => [p.id, p.disabled]), [["input_values#ticket", "not_text"], ["input_values#tone", null]]);
  const list = real("action", { input_values: ["x"] }, { inputs: INPUTS });
  assert.deepEqual(list.places.map((p) => p.disabled), ["not_text", "not_text"]);
});

test("an If and a Switch of a pipeline have the places of their conditions wherever they stand, a Timer has none and says so", () => {
  const holds = (left) => ({ type: "group", mode: "all", items: [{ type: "condition", value_type: "string", operator: "equals", left, right: "" }] });
  const where = { action: {}, "in a stage": { stage_id: "s1" }, "on the line": { stage_id: null } };
  for (const [name, place] of Object.entries(where)) {
    const decide = { id: "d", kind: "if", name: "Decide", config: { conditions: holds("${node:w.data.greeting}") }, ...place };
    const found = placesOf(decide, DESCRIBED.get("if").settings);
    assert.deepEqual(found.places.map((p) => [p.id, p.state, p.disabled]), [["conditions#items.0.left", "text", null], ["conditions#items.0.right", "empty", null]], name);
    const route = { id: "r", kind: "switch", name: "Route", config: { rules: [{ id: "r1", name: "Gold", conditions: holds("") }] }, ...place };
    const rules = placesOf(route, DESCRIBED.get("switch").settings);
    assert.deepEqual(rules.places.map((p) => [p.id, p.label]), [["rules#0.conditions.items.0.left", "Rule 1 (Gold), condition 1: left value"], ["rules#0.conditions.items.0.right", "Rule 1 (Gold), condition 1: right value"]], name);
    assert.equal(rules.reason, null, name);
    const wait = placesOf({ id: "t", kind: "timer", name: "Pause", config: { seconds: 5 }, ...place }, DESCRIBED.get("timer").settings);
    assert.deepEqual([wait.places, wait.elsewhere, wait.reason], [[], [], "none"], name);
  }
});

// ── the inputs of the action of a guard attached to the node (ADR-177 P7) ──

const GUARD_INPUTS = [{ name: "history", type: "text", required: true, description: "The record" }, { name: "rounds", type: "number", required: true, default: "5" }];
const guardPlace = (scopeType, values = {}) => ({ id: "a1", guard: "Health", scopeType, inputs: GUARD_INPUTS, input_values: values });

test("a guard attached to the node that runs an action with inputs offers one place per input, after the settings, grouped by the guard, with what it maps now", () => {
  const found = placesOf(node(), [setting("url")], { guards: [guardPlace("node", { rounds: "${input.max}" })] });
  assert.deepEqual(keys(found), ["url", "guard:a1", "guard:a1"]);
  assert.deepEqual(
    found.places.slice(1).map((p) => [p.id, p.kind, p.path, p.label, p.group, p.words, p.help, p.maxLength, p.state, p.text, p.disabled, p.referenceScope, p.guard]),
    [
      ["guard:a1#history", "path", ["history"], "input history", "Guard “Health”", "Guard “Health”: input history", "The record", 100000, "empty", "", null, "all", { attachmentId: "a1", name: "Health", input: "history" }],
      ["guard:a1#rounds", "path", ["rounds"], "input rounds", "Guard “Health”", "Guard “Health”: input rounds", "", 100000, "text", "${input.max}", null, "all", { attachmentId: "a1", name: "Health", input: "rounds" }],
    ],
  );
  assert.deepEqual(found.places[2].value, { rounds: "${input.max}" }, "the value is the place's whole mapping: a write keeps what it does not change");
});

test("a guard's place makes a node a target that has no place of its own, and on a stage or an action card it may not read the inputs or the loop of an action", () => {
  const codeOnly = [setting("code", { type: "code", references: "context" })];
  assert.equal(placesOf(node(), codeOnly).reason, "code");
  const found = placesOf(node(), codeOnly, { guards: [guardPlace("stage")] });
  assert.equal(found.reason, null);
  assert.deepEqual(found.places.map((p) => p.referenceScope), ["guard", "guard"]);
  assert.deepEqual(placesOf(node(), codeOnly, { guards: [guardPlace("action")] }).places.map((p) => p.referenceScope), ["guard", "guard"]);
});
