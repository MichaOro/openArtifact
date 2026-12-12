/* The pure part of the guard library (static/js/guards/model.js): the one line about a guard, "Used in N places", the
 * shield's plural tooltip that never says "active", what the "Add a guard" popup offers and what the editor saves. */
import assert from "node:assert/strict";
import { test } from "node:test";

const G = await import("../../openartifact/static/js/guards/model.js");

const SERVER_SCHEMA = {
  consequences: [{ key: "pause", available: true }],
  fields: [
    { key: "runs", kind: "count", options: [], operators: ["at_least"], units: [] },
    { key: "idle", kind: "duration", options: [], operators: ["at_least"], units: ["hours", "minutes", "seconds"] },
  ],
};
const SCHEMA = G.builderSchema(SERVER_SCHEMA);
const idle = { type: "group", mode: "all", items: [{ type: "condition", field: "idle", op: "at_least", value: 900 }] };

function guard(name, extra = {}) {
  return { id: name.toLowerCase(), name, description: "", scope_types: ["pipeline", "stage", "action"], attachments: [], used_by: 0, ...extra };
}

test("a guard is one line: its trigger and its condition in words", () => {
  const stall = { trigger: { type: "interval", every_seconds: 60, for_seconds: 300 }, when: idle };
  assert.equal(G.summaryLine(stall, SCHEMA), "Every 1 minute, held 5 minutes · Time without progress is at least 15 minutes");
  const round = { trigger: { type: "event", events: ["enter", "leave"] }, when: { type: "group", mode: "all", items: [] } };
  assert.equal(G.summaryLine(round, SCHEMA), "On entered, left · No condition (never fires)");
});

test("the use of a definition is counted in places, and only an unused one can be deleted", () => {
  assert.equal(G.usedText(0), "Not used yet");
  assert.equal(G.usedText(1), "Used in 1 place");
  assert.equal(G.usedText(3), "Used in 3 places");
  assert.equal(G.deleteBlocked(guard("A")), "");
  assert.equal(G.deleteBlocked(guard("A", { used_by: 2 })), "Detach it first: it is used in 2 places");
});

test("the shield says how many guards are configured, in the plural that fits, and never that they are active", () => {
  assert.equal(G.shieldText(1), "1 guard configured");
  assert.equal(G.shieldText(4), "4 guards configured");
  assert.doesNotMatch(G.shieldText(2), /active/i);
});

test("the popup offers what may watch the scope, is not attached there yet and matches the search", () => {
  const onStage = { id: "a1", scope_type: "stage", scope_id: "s1", pipeline_id: "p", enabled: true };
  const guards = [
    guard("Stall guard", { attachments: [onStage], used_by: 1 }),
    guard("Health guard", { scope_types: ["stage"], description: "an agent judges the rounds" }),
    guard("Action only", { scope_types: ["action"] }),
    guard("Runtime guard"),
  ];
  assert.deepEqual(G.attachable(guards, "stage", "s1").map((g) => g.name), ["Health guard", "Runtime guard"]);
  assert.deepEqual(G.attachable(guards, "stage", "s2").map((g) => g.name), ["Health guard", "Runtime guard", "Stall guard"]);
  assert.deepEqual(G.attachable(guards, "stage", "s2", "JUDGES").map((g) => g.name), ["Health guard"], "the description is searched too");
  assert.deepEqual(G.attachable(guards, "action", "x").map((g) => g.name), ["Action only", "Runtime guard", "Stall guard"]);
  assert.deepEqual(G.attachedTo(guards, "stage", "s1"), [{ attachment: onStage, guard: guards[0] }]);
  assert.deepEqual([...G.countsByScope(guards, "p")], [["stage|s1", 1]]);
  assert.equal(G.countsByScope(guards, "other").size, 0);
});

test("the editor saves the trigger of its kind only, the scopes in their order, and says what is missing", () => {
  const state = { ...G.blank("Mine"), scope_types: ["action", "stage"], trigger: { type: "interval", every_seconds: 60, events: ["enter"] } };
  assert.deepEqual(G.body(state).trigger, { type: "interval", every_seconds: 60, for_seconds: 0, cooldown_seconds: 0 });
  assert.deepEqual(G.body(state).scope_types, ["stage", "action"]);
  assert.equal(G.problem({ ...state, name: "  " }, SCHEMA), "Give the guard a name.");
  assert.equal(G.problem({ ...state, scope_types: [] }, SCHEMA), "Choose at least one kind of scope it can watch.");
  assert.equal(G.problem({ ...state, trigger: { type: "event", events: [] } }, SCHEMA), "Choose at least one event.");
  assert.equal(G.problem(state, SCHEMA), "");
});

const place = (id, scope_type, scope_id, extra = {}) => ({ id, scope_type, scope_id, graph_id: extra.graph_id ?? "p", enabled: true, ...extra });

test("the scopes of a pipeline and of an action definition are counted by the graph that holds them", () => {
  const guards = [
    guard("Stall", { attachments: [place("a1", "pipeline", "p"), place("a2", "action", "n1"), place("a3", "node", "code", { graph_id: "def", scope_name: "Summarise" })] }),
    guard("Round", { attachments: [place("a4", "definition", "def", { graph_id: "def" }), place("a5", "action", "n1")] }),
  ];
  assert.deepEqual([...G.countsByScope(guards, "p")], [["pipeline|p", 1], ["action|n1", 2]]);
  assert.deepEqual([...G.countsByScope(guards, "def")], [["node|code", 1], ["definition|def", 1]]);
  assert.equal(G.isGraphScope("pipeline") && G.isGraphScope("definition"), true);
  assert.equal(G.isGraphScope("stage") || G.isGraphScope("action") || G.isGraphScope("node"), false);
});

test("the guards inside an action are listed by name with what they watch, and an action without a definition has none", () => {
  const guards = [
    guard("Stall", { attachments: [place("a3", "node", "code", { graph_id: "def", scope_name: "Summarise" })] }),
    guard("Round", { attachments: [place("a4", "definition", "def", { graph_id: "def" }), place("a5", "action", "n1")] }),
  ];
  const inner = G.innerOf(guards, "def");
  assert.deepEqual(inner.map(({ guard: g, attachment }) => [g.name, attachment.scope_type]), [["Round", "definition"], ["Stall", "node"]]);
  assert.equal(G.innerScopeText(inner[0].attachment), "The whole action");
  assert.equal(G.innerScopeText(inner[1].attachment), "Node Summarise");
  assert.deepEqual(G.innerOf(guards, null), []);
  assert.deepEqual(G.innerOf(guards, "other"), []);
});

test("a node of an action is offered the guards that are not attached to it, and its inner guards count in the card's shield", () => {
  const all = ["pipeline", "stage", "action", "definition", "node"];
  const guards = [guard("Stall", { scope_types: all, attachments: [place("a3", "node", "code", { graph_id: "def" })] }), guard("Round", { scope_types: all }), guard("Stage only", { scope_types: ["stage"] })];
  assert.deepEqual(G.attachable(guards, "node", "code").map((g) => g.name), ["Round"]); // not the one that is there, not the one that may not watch a node
  assert.deepEqual(G.attachable(guards, "node", "other").map((g) => g.name), ["Round", "Stall"]);
  assert.equal(G.shieldCount(1, 2), 3);
  assert.equal(G.shieldText(G.shieldCount(0, 1)), "1 guard configured");
});

test("a firing-rate step says from which firing on and how often, in rounds or in time", () => {
  assert.equal(G.escalationText({ from_firing: 2, every_runs: 3 }), "From firing 2 on: every 3 rounds");
  assert.equal(G.escalationText({ from_firing: 1, every_runs: 1 }), "From firing 1 on: every round");
  assert.equal(G.escalationText({ from_firing: 4, every_seconds: 300 }), "From firing 4 on: every 5 minutes");
});

test("the preview says for how many running scopes the condition holds, or that nothing runs", () => {
  assert.equal(G.previewText({ running_scopes: 3, matching: 1 }), "Its condition holds for 1 of 3 running scopes right now.");
  assert.equal(G.previewText({ running_scopes: 0, matching: 0 }), "Nothing it watches runs right now.");
});

test("an attachment links to its holder (a pipeline or an action definition) and says what it watches", () => {
  const stage = { holder_kind: "pipeline", graph_id: "p1", holder_name: "Flow", scope_type: "stage", scope_name: "Gap" };
  assert.deepEqual(G.attachmentPlace(stage), { href: "/pipelines/p1", holder: "Pipeline Flow", watches: "Stage Gap" });
  const whole = { holder_kind: "action", graph_id: "a1", holder_name: "Judge", scope_type: "definition", scope_name: "Judge" };
  assert.deepEqual(G.attachmentPlace(whole), { href: "/actions/a1", holder: "Action definition Judge", watches: "Action definition" });
});

test("a guard's versions: the words that differ from a graph's, null for the rest, and the calls under /api/guards/{id}", async () => {
  assert.match(G.versionWords("note_nothing_published"), /this guard watches nothing yet/);
  assert.match(G.versionWords("note_changed", { number: 3 }), /version 3.*Switching the guard on or off acts at once/);
  assert.match(G.versionWords("publish_confirm"), /a running execution keeps its version/);
  assert.equal(G.versionWords("discard_confirm"), null, "the words of a graph are used for what does not differ");
  const seen = [];
  const calls = G.versionCalls(async (url, method) => seen.push(`${method} ${url}`));
  await calls.versions("g 1");
  await calls.version("g 1", 2);
  await calls.publish("g 1");
  await calls.republish("g 1", 2);
  await calls.discard("g 1");
  assert.deepEqual(seen, [
    "GET /api/guards/g%201/versions",
    "GET /api/guards/g%201/versions/2",
    "POST /api/guards/g%201/publish",
    "POST /api/guards/g%201/versions/2/republish",
    "POST /api/guards/g%201/draft/discard",
  ]);
});

test("a guard fires every time unless it was set to fire only the first time, and the editor saves what is set", () => {
  assert.equal(G.blank("x").fire, "every");
  assert.equal(G.body({ ...G.blank("x") }).fire, "every");
  assert.equal(G.body({ ...G.blank("x"), fire: "once" }).fire, "once");
  const old = G.blank("x");
  delete old.fire; // a state made before the setting existed
  assert.equal(G.body(old).fire, "every");
});

test("the editor sends the tags the guard carries (ADR-176), and a state without the field leaves them as they are", () => {
  assert.deepEqual(G.blank("x").tags, [], "a new guard starts without tags");
  assert.deepEqual(G.body({ ...G.blank("x"), tags: ["Jira", "GitHub"] }).tags, ["Jira", "GitHub"], "in their order: the first is the one a row shows");
  const read = G.blank("x");
  delete read.tags; // a guard read from somewhere that has no tags
  assert.equal("tags" in G.body(read), false, "no tags field: the server keeps the guard's tags instead of taking them all off");
});

test("an attachment to a guard nobody published is inactive; one without the field is not", () => {
  assert.equal(G.isInactive({ guard_published: false }), true);
  assert.equal(G.isInactive({ guard_published: true }), false);
  assert.equal(G.isInactive({}), false);
});

const RULES = await import("../../openartifact/static/js/components/rule-model.js");
const LANES = [
  { id: "0d5e3de1-f064-458f-907e-55c9d993c55b", title: "Optional" },
  { id: "5795565a-1820-4af8-8c60-39586259ba4d", title: "MVP" },
];
const LANE_SERVER_SCHEMA = {
  consequences: [{ key: "pause", available: true }],
  fields: [{ key: "lane.", prefix: "lane.", names: "lanes", kind: "count", minimum: 0, options: [], operators: ["equals"], units: [] }],
};

test("a condition on a lane holds the lane's id and says its title; a lane that is gone is named by its id; no lane chosen is not complete", () => {
  const schema = G.builderSchema(LANE_SERVER_SCHEMA, LANES);
  const field = schema.fields[0];
  assert.equal(field.names, "lanes");
  assert.deepEqual(field.lanes, LANES);
  const on = (id) => ({ type: "group", mode: "all", items: [{ type: "condition", field: `lane.${id}`, op: "equals", value: 0 }] });
  const gone = "ffffffff-0000-4000-8000-000000000000";
  assert.match(RULES.describe(on(LANES[1].id), schema), / MVP /, "the title is said");
  assert.doesNotMatch(RULES.describe(on(LANES[1].id), schema), new RegExp(LANES[1].id), "not the id");
  assert.match(RULES.describe(on(gone), schema), new RegExp(gone), "a lane that is gone is named by its id");
  assert.equal(RULES.shownName(field, `lane.${LANES[0].id}`), "Optional");
  assert.equal(RULES.isComplete(on(LANES[0].id), schema), true, "an id has hyphens and may start with a digit: it is not a result field's name");
  assert.equal(RULES.isComplete(on(""), schema), false, "no lane chosen yet");
});

test("the guard values are the server's list with their texts, one value per lane named as the engine names it, and none of the lanes without lanes", () => {
  const server = [
    { name: "guard_name", type: "text", label: "Name of the guard", when: "always", field: null, unit: null, family: null },
    { name: "guard_idle", type: "number", label: "Time without progress", when: "always", field: "idle", unit: "seconds", family: null },
    { name: "guard_agent_turns", type: "number", label: "Agent rounds", when: "agent", field: "agent.turns", unit: null, family: null },
    { name: "guard_lane_", type: "number", label: "Artifacts in lane", when: "lane", field: "lane.", unit: null, family: "lanes" },
  ];
  assert.deepEqual(G.guardValues(server, [{ id: "a-b-c", title: "Review" }]), [
    { name: "guard_name", type: "text", text: "Name of the guard", when: "" },
    { name: "guard_idle", type: "number", text: "Time without progress, in seconds", when: "" },
    { name: "guard_agent_turns", type: "number", text: "Agent rounds", when: "only once an agent did something" },
    { name: "guard_lane_a_b_c", type: "number", text: "Artifacts in lane Review", when: "only when the condition names a lane" },
  ]);
  assert.deepEqual(G.guardValues(server, []).map((v) => v.name), ["guard_name", "guard_idle", "guard_agent_turns"]);
  assert.deepEqual(G.guardValues(undefined, undefined), []);
});

// ── the inputs of a guard's action, filled where the guard is attached (ADR-177 §5.7) ──

const CONTRACTS = new Map([
  ["judge", { inputs: [{ name: "history", type: "text", required: true }, { name: "rounds", type: "number", required: true, default: "5" }, { name: "note", type: "text" }] }],
  ["bare", { inputs: [] }],
]);

test("a guard needs inputs only when it runs an action whose contract declares some, and only once that contract is read", () => {
  assert.deepEqual(G.inputsOfGuard(guard("A", { runs_action_id: "judge" }), CONTRACTS).map((i) => i.name), ["history", "rounds", "note"]);
  assert.deepEqual(G.inputsOfGuard(guard("B", { runs_action_id: null }), CONTRACTS), [], "no action: no inputs");
  assert.deepEqual(G.inputsOfGuard(guard("C", { runs_action_id: "bare" }), CONTRACTS), [], "an action that declares none");
  assert.deepEqual(G.inputsOfGuard(guard("D", { runs_action_id: "unread" }), CONTRACTS), [], "a contract not read yet shows no rows");
  assert.deepEqual(G.inputsOfGuard(guard("E", { action_id: "judge" }), CONTRACTS), [], "the draft's choice is not what runs: runs_action_id is");
});

test("a place misses a required input that has no value and no default; blanks are no value; an optional one is never missing", () => {
  const { inputs } = CONTRACTS.get("judge");
  assert.deepEqual(G.missingInputs(inputs, {}), ["history"], "rounds has a default, note is optional");
  assert.deepEqual(G.missingInputs(inputs, { history: "   " }), ["history"]);
  assert.deepEqual(G.missingInputs(inputs, { history: "${node:n1.output}" }), []);
  assert.deepEqual(G.missingInputs(inputs, undefined), ["history"]);
  assert.deepEqual(G.missingInputs([{ name: "x", required: true, default: "  " }], {}), ["x"], "a default of blanks is no default");
});

test("a field of a place reads the action's inputs and loop only on a node: every other scope says guard", () => {
  assert.equal(G.referenceScopeOf("node"), "all");
  for (const scope of ["pipeline", "stage", "action", "definition"]) assert.equal(G.referenceScopeOf(scope), "guard", scope);
});

test("the dialogs say which action runs, where, and what an empty required input does: the guard's fallback", () => {
  assert.equal(G.inputsIntro({ actionName: "Logic Health Guard", version: 4, where: "at the stage “Review”" }), "Runs “Logic Health Guard” (v4) when it fires at the stage “Review”. The values are read when it fires.");
  assert.equal(G.inputsIntro({ actionName: "Judge", version: null, where: "at the node “Check”" }), "Runs “Judge” when it fires at the node “Check”. The values are read when it fires.");
  assert.equal(
    G.emptyRequiredText({ published_version: 1, published_fallback: "abort", fallback: "abort" }),
    "A required input without a value fails the guard's action when it fires; then “If its action fails” decides (now: Abort the run).",
  );
  assert.match(G.emptyRequiredText({ published_version: 2, published_fallback: "continue" }), /now: Continue \(only record it\)\)\.$/);
  assert.match(G.emptyRequiredText({ published_version: 2 }), /now: Pause the run\)\.$/, "pause is the default fallback");
});

test("the sentence on an empty required input names the fallback of the published version, which a run freezes, not the draft's", () => {
  // the draft changed the fallback to Continue and is not published: a run still does what version 3 says
  assert.match(G.emptyRequiredText({ published_version: 3, published_fallback: "abort", fallback: "continue" }), /now: Abort the run\)\.$/);
  // never published: it watches nothing, and the sentence says so in the words of the shield's row
  const never = G.emptyRequiredText({ published_version: null, published_fallback: null, fallback: "abort" });
  assert.match(never, /now: not published, it watches nothing yet\)\.$/);
  assert.doesNotMatch(never, /Abort/, "the draft's fallback is not what happens");
});

test("the guard window lists what the chosen action takes: name, type in words, and what it needs in the words of the mapping rows", () => {
  const { inputs } = CONTRACTS.get("judge");
  assert.deepEqual(G.inputLines(inputs), [
    { name: "history", type: "Text", need: "(required)" },
    { name: "rounds", type: "Number", need: "(required) · Default: 5" },
    { name: "note", type: "Text", need: "" },
  ]);
  assert.deepEqual(G.inputLines([{ name: "ok", type: "boolean", default: "true" }]), [{ name: "ok", type: "True or false", need: "Default: true" }]);
  assert.deepEqual(G.inputLines(undefined), [], "an action that declares none: no lines");
  assert.equal(G.inputsHeading(4), "Inputs of the action (v4 runs)");
  assert.equal(G.inputsHeading(null), "Inputs of the action", "an action never published runs its draft: no version");
});

test("the guard window says the places still map another action only when the published version runs another one than the draft chose", () => {
  const published = guard("P", { published_version: 2, runs_action_id: "judge" });
  assert.equal(G.inputsWaitForPublish(published, "judge"), false, "the same action: the places fill these inputs now");
  assert.equal(G.inputsWaitForPublish(published, "other"), true);
  assert.equal(G.inputsWaitForPublish(guard("Q", { published_version: 2, runs_action_id: null }), "judge"), true, "the published version runs no action");
  assert.equal(G.inputsWaitForPublish(guard("R", { published_version: null, runs_action_id: "judge" }), "judge"), false, "never published: the draft's is what the places map");
  assert.equal(G.inputsWaitForPublish(guard("S"), "judge"), false, "a new guard (no published version)");
  assert.equal(G.inputsWaitForPublish(published, null), false, "no action chosen");
});

test("a place in the Usage tab says whether it gives its guard's action what it needs, in the words and with the mark of the editors", () => {
  const { inputs } = CONTRACTS.get("judge");
  const missing = G.placeInputs(inputs, {});
  assert.deepEqual(missing.missing, G.missingInputs(inputs, {}), "the one rule of the editors");
  assert.equal(missing.text, "A required input of its action has no value here: history");
  assert.equal(missing.mark, true);
  const given = G.placeInputs(inputs, { history: "${node:n1.output}" });
  assert.deepEqual([given.text, given.mark, given.needs], ["Every required input of its action has a value.", false, true]);
  const unknown = G.placeInputs(inputs, { history: "x", mood: "y", age: "z", blank: "  " });
  assert.deepEqual(unknown.unknown, ["age", "mood"], "a blank value is no value");
  assert.equal(unknown.text, "Values its action does not take (they are not used): age, mood");
  assert.equal(unknown.mark, true);
  const both = G.placeInputs(inputs, { mood: "y" });
  assert.equal(both.text, "A required input of its action has no value here: history Values its action does not take (they are not used): mood");
  // the guard runs no action that takes inputs: nothing to say, unless the place still holds values
  assert.deepEqual(G.placeInputs([], {}), { needs: false, missing: [], unknown: [], mark: false, text: "" });
  const unused = G.placeInputs([], { history: "x" });
  assert.deepEqual([unused.unknown, unused.mark], [["history"], true]);
});

test("the calls of a guard's versions keep what Publish and Publish again answered about the places, and give the notice once", async () => {
  const sent = [];
  const findings = [{ level: "warning", code: "contract_input_new", where: "Guard 'G' at stage 'S' of pipeline 'P'", message: "no value for 'mood'" }];
  const calls = G.keepingFindings(
    G.versionCalls(async (url, method) => {
      sent.push(`${method} ${url}`);
      return url.endsWith("/republish") ? { guard: {}, version: {}, findings: [] } : { guard: {}, version: {}, findings };
    }),
  );
  assert.equal(calls.takeFindings(), null, "nothing published yet");
  await calls.publish("g1");
  const said = calls.takeFindings();
  assert.equal(said.title, "Published: check where the guard is attached");
  assert.equal(said.items[0].label, "Guard 'G' at stage 'S' of pipeline 'P'");
  assert.equal(calls.takeFindings(), null, "given once");
  await calls.republish("g1", 1);
  assert.equal(calls.takeFindings(), null, "an answer without findings says nothing");
  await calls.versions("g1");
  assert.deepEqual(sent, ["POST /api/guards/g1/publish", "POST /api/guards/g1/versions/1/republish", "GET /api/guards/g1/versions"]);
});

test("the Inputs entry of a guard's row names the guard and, while it misses some, the inputs without a value", () => {
  assert.equal(G.inputsButtonText("Logic health"), "Inputs of Logic health");
  assert.equal(G.inputsButtonText("Logic health", ["history", "log"]), "Inputs of Logic health: no value for history, log");
});

test("the buttons of a guard's row are one flexible icon list: Inputs before Detach, only the active ones, no gap", async () => {
  const { ROW_TOOLS, ROW_ORDER } = await import("../../openartifact/static/js/guards/guard-popover.js");
  const { shownKeys, placeOf } = await import("../../openartifact/static/js/components/icon-list-model.js");
  assert.deepEqual(ROW_TOOLS.allow, ["inputs", "detach"]);
  assert.equal(ROW_TOOLS.inactive, "detach", "an inactive entry is not in the row at all");
  const entry = (key, visible) => ({ key, order: placeOf(ROW_TOOLS, key), visible });
  assert.deepEqual(shownKeys([entry("detach", true), entry("inputs", true)]), ["inputs", "detach"]);
  assert.deepEqual(shownKeys([entry("detach", true), entry("inputs", false)]), ["detach"]);
  assert.ok(ROW_ORDER.inputs < ROW_ORDER.detach, "Detach stays the right-most, where it always was");
  assert.throws(() => placeOf(ROW_TOOLS, "switch"), /"switch" is not allowed here \(allowed: inputs, detach\)/);
});

test("after a publication that changed what the places map, the window lists each place as a warning to look at, with nothing to confirm", () => {
  assert.equal(G.publishedFindings([]), null);
  assert.equal(G.publishedFindings(undefined), null, "an answer without findings says nothing");
  const where = "Guard 'Logic health' at node 'Summarise' of action 'Analyze'";
  const said = G.publishedFindings([
    { level: "warning", code: "contract_input_new", where, message: `${where} has no value for the new required input 'mood'` },
  ]);
  assert.equal(said.title, "Published: check where the guard is attached");
  assert.match(said.message, /no longer fits everywhere \(1 warning\(s\)\)/);
  assert.deepEqual(said.items, [{ level: "warning", mark: "Warning", label: where, text: `${where} has no value for the new required input 'mood'` }]);
  assert.equal(said.blocked, true, "a notice: the publication is done, there is nothing to confirm");
});

// ── the places the Mapping tab draws (ADR-177 P7) ──

test("the Mapping tab reads the places of the graph on a node, a stage or an action card whose guard runs an action with inputs, with the values of the declared inputs", () => {
  const at = (id, scope_type, scope_id, input_values, graph_id = "g1") => ({ id, graph_id, scope_type, scope_id, input_values });
  const health = guard("Health", {
    runs_action_id: "judge",
    attachments: [
      at("p-node", "node", "n1", { rounds: "${node:x.output}", history: "${node:y.output}", gone: "${node:z.output}" }),
      at("p-stage", "stage", "s1", { history: "${node:y.output}" }),
      at("p-whole", "definition", null, { history: "${node:y.output}" }), // the whole graph: no card, dialog only
      at("p-other", "node", "n9", { history: "${node:y.output}" }, "g2"), // another graph
      at("p-empty", "node", "n2", { history: "  " }), // a required input without a value: nothing to draw (the shield's row marks it)
    ],
  });
  const bare = guard("Bare", { runs_action_id: "bare", attachments: [at("q", "node", "n1", { history: "${node:y.output}" })] });
  const none = guard("Plain", { runs_action_id: null, attachments: [at("r", "node", "n1", { history: "${node:y.output}" })] });
  const places = G.mappedPlaces([none, bare, health], "g1", CONTRACTS);
  assert.deepEqual(
    places.map((p) => [p.id, p.reader, p.guard, p.input_values]),
    [
      ["p-node", "n1", "Health", { history: "${node:y.output}", rounds: "${node:x.output}" }],
      ["p-stage", "s1", "Health", { history: "${node:y.output}" }],
    ],
    "in the order the action declares its inputs; a name it does not declare is left out (it is ignored when the guard fires)",
  );
  assert.deepEqual(G.missingInputs(CONTRACTS.get("judge").inputs, { history: "  " }), ["history"], "the place without a value is still marked where its guard is listed");
  assert.deepEqual(G.mappedPlaces([bare, none], "g1", CONTRACTS), [], "a guard whose action declares no inputs, or that runs none, shows nothing new");
  assert.deepEqual(G.mappedPlaces([health], "g1", new Map()), [], "the contract not read yet: nothing yet");
});

test("the picker reads the places of the guards attached to one node that take inputs, on or off, with their whole mapping", () => {
  const at = (id, scope_type, scope_id, input_values, extra = {}) => ({ id, graph_id: "g1", scope_type, scope_id, input_values, enabled: true, ...extra });
  const health = guard("Health", { runs_action_id: "judge", attachments: [at("p1", "node", "n1", { history: "a", gone: "b" }, { enabled: false }), at("p2", "stage", "s1", {}), at("p3", "definition", null, {})] });
  const bare = guard("Bare", { runs_action_id: "bare", attachments: [at("q", "node", "n1", {})] });
  const places = G.inputPlacesOf([bare, health], "g1", "n1", CONTRACTS);
  assert.deepEqual(places.map((p) => [p.id, p.guard, p.scopeType, p.inputs.map((i) => i.name), p.input_values]), [["p1", "Health", "node", ["history", "rounds", "note"], { history: "a", gone: "b" }]]);
  assert.deepEqual(G.inputPlacesOf([health], "g1", "s1", CONTRACTS).map((p) => p.scopeType), ["stage"]);
  assert.deepEqual(G.inputPlacesOf([health], "g1", null, CONTRACTS), [], "the whole graph has no card to drop on");
});
