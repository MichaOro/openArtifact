import assert from "node:assert/strict";
import { test } from "node:test";

const { planSettings, groupsOf, isSet, optionLabel } = await import("../../openartifact/static/js/editor/settings-plan.js");

const s = (key, extra = {}) => ({ key, label: key, type: "text", default: null, stored_in: "config", section: "definition", level: "core", inherits: null, ...extra });
const node = (config = {}) => ({ id: "n", kind: "http", config });

test("a setting is set when the node stores a value for it; a column setting always is", () => {
  assert.equal(isSet(node({ a: "x" }), s("a")), true);
  assert.equal(isSet(node({ a: null }), s("a")), false);
  assert.equal(isSet(node({}), s("a")), false);
  assert.equal(isSet({ seconds: 5 }, s("seconds", { stored_in: "column" })), true);
});

test("a stored default is no configuration, except where a parent supplies the value", () => {
  const timeout = s("timeout", { type: "integer", default: 30 });
  assert.equal(isSet(node({ timeout: 30 }), timeout), false, "a new node stores the defaults of its settings");
  assert.equal(isSet(node({ timeout: 45 }), timeout), true);
  assert.equal(isSet(node({ secrets: "" }), s("secrets", { default: "" })), false);
  assert.equal(isSet(node({ secrets: "API_KEY" }), s("secrets", { default: "" })), true);
  assert.equal(isSet(node({ temperature: 0.2 }), s("temperature", { inherits: "agent", default: null })), true, "an override equal to the agent's value is still an override");
});

test("core settings are shown, optional ones only once set, the rest is offered, advanced ones are folded", () => {
  const settings = [
    s("url"),
    s("headers", { level: "optional" }),
    s("body", { level: "optional" }),
    s("timeout", { section: "behaviour", level: "optional" }),
    s("status", { section: "behaviour", level: "advanced" }),
    s("on_failure", { section: "behaviour" }),
  ];
  const plan = planSettings(settings, node({ headers: "A: b" }));
  const [definition, behaviour] = plan.sections;
  assert.deepEqual(definition.core.map((x) => x.key), ["url"]);
  assert.deepEqual(definition.shown.map((x) => x.key), ["headers"], "a configured optional setting is always visible");
  assert.deepEqual(definition.available.map((x) => x.key), ["body"]);
  assert.deepEqual(behaviour.core.map((x) => x.key), ["on_failure"]);
  assert.deepEqual(behaviour.available.map((x) => x.key), ["timeout"]);
  assert.deepEqual(behaviour.advanced.settings.map((x) => x.key), ["status"]);
  assert.equal(behaviour.advanced.open, false);
  assert.equal(plan.columns, 2);
});

test("an advanced setting that is set opens its disclosure", () => {
  const settings = [s("url"), s("status", { section: "behaviour", level: "advanced" })];
  assert.equal(planSettings(settings, node({ status: "200" })).sections[1].advanced.open, true);
  assert.equal(planSettings(settings, node({})).sections[1].advanced.open, false);
});

test("a node without behaviour settings has one column and no empty section", () => {
  const plan = planSettings([s("value"), s("case_1")], node());
  assert.equal(plan.columns, 1);
  assert.deepEqual(plan.sections.map((x) => x.id), ["definition"], "an empty section is not part of the plan");
});

test("a node whose only settings are behaviour ones also has one column", () => {
  const plan = planSettings([s("on_failure", { section: "behaviour" })], node());
  assert.equal(plan.columns, 1);
  assert.deepEqual(plan.sections.map((x) => x.id), ["behaviour"]);
});

test("skipped keys are left out (the agent block draws them itself)", () => {
  const plan = planSettings([s("agent_id"), s("inputs"), s("user_prompt", { inherits: "agent" })], node(), { skip: ["agent_id", "inputs"] });
  assert.deepEqual(plan.sections[0].core.map((x) => x.key), ["user_prompt"]);
});

test("a node of an inherited setting is overridden when it stores a value, and optional inherited ones wait in the menu", () => {
  const settings = [s("temperature", { section: "behaviour", level: "optional", inherits: "agent" }), s("retries", { section: "behaviour", level: "optional", inherits: "agent" })];
  const plan = planSettings(settings, node({ retries: 1 }));
  assert.deepEqual(plan.sections[0].shown.map((x) => x.key), ["retries"]);
  assert.deepEqual(plan.sections[0].available.map((x) => x.key), ["temperature"]);
});

test("settings of one group stay together in the order they were declared", () => {
  const list = [s("a", { group: "Model" }), s("b", { group: "Model" }), s("c"), s("d", { group: "Limits" })];
  assert.deepEqual(groupsOf(list).map((g) => [g.group, g.settings.map((x) => x.key)]), [["Model", ["a", "b"]], [null, ["c"]], ["Limits", ["d"]]]);
});

test("the menu names an optional setting with what applies while it is not set", () => {
  assert.equal(optionLabel(s("t", { label: "Timeout (s)", default: 30 })), "Timeout (s) · default 30");
  assert.equal(optionLabel(s("t", { label: "Temperature", inherits: "agent" }), "0.2"), "Temperature · Agent: 0.2");
  assert.equal(optionLabel(s("t", { label: "Headers" })), "Headers");
});

test("the plan follows the areas the layout of the kind names: a setting sits where its section says, an empty area is not drawn", () => {
  const settings = [
    s("url"),
    s("user_prompt", { section: "behaviour" }), // moved from Definition into Behaviour by the layout
    s("retries", { section: "custom_a1" }),
    s("model", { section: "custom_b2" }),
  ];
  const plan = planSettings(settings, node(), { sections: ["definition", "behaviour", "custom_a1", "custom_empty"] });
  assert.deepEqual(plan.sections.map((x) => x.id), ["definition", "behaviour", "custom_a1"]);
  assert.deepEqual(plan.sections.map((x) => x.core.map((y) => y.key)), [["url"], ["user_prompt"], ["retries"]]);
  assert.equal(plan.columns, 2); // three areas: two columns, the third wraps into the next row
  assert.deepEqual(planSettings(settings.slice(0, 2), node(), { sections: ["behaviour", "definition"] }).sections.map((x) => x.id), ["behaviour", "definition"]);
  const alone = planSettings([s("url")], node(), { sections: ["definition", "behaviour", "custom_a1"] });
  assert.equal(alone.columns, 1);
});

const { isShown, dependsOn } = await import("../../openartifact/static/js/editor/settings-plan.js");

test("a setting with a list of more conditions is drawn only while every one of them holds (ADR-153)", () => {
  const settings = [
    s("operator", { type: "select", default: "Get", options: ["Get", "Update"] }),
    s("object", { type: "select", default: "Body", options: ["Body", "Title"] }),
    s("value", { shown_when: { setting: "operator", values: ["Update"], and: [{ setting: "object", values: ["Body"] }] } }),
  ];
  const value = settings[2];
  const shown = (config) => isShown(settings, node(config), value);
  assert.equal(shown({ operator: "Update", object: "Body" }), true);
  assert.equal(shown({ operator: "Update", object: "Title" }), false, "the second condition fails");
  assert.equal(shown({ operator: "Get", object: "Body" }), false, "the first condition fails");
  assert.equal(shown({ operator: "Update" }), true, "the second setting's default is what it has when nothing is stored");
  assert.equal(shown({ operator: "Update", object: "Title" }), false);
  const several = s("x", { shown_when: { setting: "operator", values: ["Get", "Update"], and: [{ setting: "object", values: ["Body"] }, { setting: "operator", values: ["Update"] }] } });
  assert.equal(isShown(settings, node({ operator: "Update", object: "Body" }), several), true);
  assert.equal(isShown(settings, node({ operator: "Get", object: "Body" }), several), false, "all of them, not any");
});

test("null among the values means the setting has no value and no default (ADR-153)", () => {
  const settings = [
    s("operation", { type: "select", default: null, options: ["Add comment"] }),
    s("operator", { type: "select", default: "Get", options: ["Get"] }),
    s("old_text", { shown_when: { setting: "operation", values: ["Add comment"] } }),
    s("new_text", { shown_when: { setting: "operator", values: ["Get"], and: [{ setting: "operation", values: [null] }] } }),
    s("either", { shown_when: { setting: "operation", values: ["Add comment", null] } }),
  ];
  const [, , oldText, newText, either] = settings;
  const old = node({ operation: "Add comment" });
  const fresh = node({});
  assert.deepEqual([oldText, newText, either].map((x) => isShown(settings, old, x)), [true, false, true]);
  assert.deepEqual([oldText, newText, either].map((x) => isShown(settings, fresh, x)), [false, true, true]);
  assert.equal(isShown(settings, node({ operation: null }), newText), true, "a stored null is not set either");
  assert.equal(isShown(settings, node({ operation: "" }), newText), false, "an empty text is a value, not 'not set'");
});

test("a setting depends on the settings its options and its conditions name, the list of more conditions included", () => {
  const by = s("object", { options_by: { setting: "operator", map: {} } });
  const when = s("a", { shown_when: { setting: "x", values: ["1"] } });
  const both = s("b", { shown_when: { setting: "x", values: ["1"], and: [{ setting: "y", values: ["2"] }] } });
  assert.deepEqual(["operator", "x", "y"].map((key) => dependsOn(by, key)), [true, false, false]);
  assert.deepEqual(["operator", "x", "y"].map((key) => dependsOn(when, key)), [false, true, false]);
  assert.deepEqual(["operator", "x", "y"].map((key) => dependsOn(both, key)), [false, true, true]);
  assert.equal(dependsOn(s("plain"), "x"), false);
});

// ── "set": the other setting has a value (ADR-153, update 2026-12-13) ──

const branchKinds = () => [
  s("branch", { inherits: "agent", level: "optional", section: "behaviour" }),
  s("branch_missing", { type: "select", options: ["create", "fail"], inherits: "agent", level: "optional", section: "behaviour", shown_when: { setting: "branch", set: true } }),
];

test("a condition 'set' holds while the other setting has a value: not unset, not an empty or blank text, not an empty list", () => {
  const settings = branchKinds();
  const [, missing] = settings;
  const shown = (config) => isShown(settings, node(config), missing);
  assert.equal(shown({ branch: "export-csv" }), true);
  assert.equal(shown({ branch: "${card.slug}" }), true, "a reference is a value: the dialog cannot know what it will resolve to");
  assert.equal(shown({}), false, "nothing stored");
  for (const empty of [null, "", "   "]) assert.equal(shown({ branch: empty }), false, `${JSON.stringify(empty)} is no value`);
  const list = [s("tags", { type: "lines" }), s("m", { shown_when: { setting: "tags", set: true } })];
  assert.equal(isShown(list, node({ tags: [] }), list[1]), false, "an empty list is no value");
  assert.equal(isShown(list, node({ tags: ["a"] }), list[1]), true);
  assert.equal(isShown(list, node({ tags: 0 }), list[1]), true, "a number, zero included, is a value");
  assert.equal(isShown(list, node({ tags: false }), list[1]), true, "so is a switch that is off");
});

test("a default is a value for 'set', as it is for the values of a condition; a setting the kind does not have holds, as before", () => {
  const settings = [s("level", { type: "select", options: ["low", "high"], default: "low" }), s("m", { shown_when: { setting: "level", set: true } })];
  assert.equal(isShown(settings, node({}), settings[1]), true);
  assert.equal(isShown(settings, node({ level: "" }), settings[1]), false, "a stored empty text is not the default");
  assert.equal(isShown([settings[1]], node({}), settings[1]), true, "a condition on a setting that is not there does not hide (the manifest check refuses it)");
});

test("'set' stands beside a condition with values, in either place, and every one of them must hold", () => {
  const settings = [
    s("operator", { type: "select", options: ["Get", "Update"], default: "Get" }),
    s("branch"),
    s("last", { shown_when: { setting: "operator", values: ["Update"], and: [{ setting: "branch", set: true }] } }),
    s("first", { shown_when: { setting: "branch", set: true, and: [{ setting: "operator", values: ["Update"] }] } }),
  ];
  const [, , last, first] = settings;
  for (const setting of [last, first]) {
    assert.equal(isShown(settings, node({ operator: "Update", branch: "x" }), setting), true);
    assert.equal(isShown(settings, node({ operator: "Update" }), setting), false, "the branch is missing");
    assert.equal(isShown(settings, node({ operator: "Get", branch: "x" }), setting), false, "the operator is another");
  }
});

test("a setting the agent supplies counts as set while the node has no value of its own; the node's own value, even an empty one, wins", () => {
  const settings = branchKinds();
  const [, missing] = settings;
  const agent = (values) => (key) => values[key];
  const shown = (config, supplied) => isShown(settings, node(config), missing, agent(supplied));
  assert.equal(shown({}, { branch: "export-csv" }), true, "the agent names the branch, so the node may say what happens when it is missing");
  assert.equal(shown({ branch: null }, { branch: "export-csv" }), true, "a stored null is not an override");
  assert.equal(shown({}, { branch: null }), false);
  assert.equal(shown({}, { branch: "" }), false, "an empty text of the agent is no branch");
  assert.equal(shown({ branch: "" }, { branch: "export-csv" }), false, "the node overrides the branch with none: the run makes a branch of its own");
  assert.equal(shown({ branch: "other" }, { branch: "" }), true);
  assert.equal(isShown(settings, node({}), missing), false, "without a parent's values nothing is supplied");
  // a setting that inherits from nothing takes nothing from the parent
  const plain = [s("branch"), s("m", { shown_when: { setting: "branch", set: true } })];
  assert.equal(isShown(plain, node({}), plain[1], agent({ branch: "export-csv" })), false);
});

test("a setting that is not shown is neither drawn nor offered, and what the node stores for it stays as it is", () => {
  const settings = branchKinds();
  const stored = { branch_missing: "fail" };
  const idle = node({ ...stored });
  const plan = planSettings(settings, idle);
  const keys = (list) => list.flatMap((x) => [...x.core, ...x.shown, ...x.available, ...x.advanced.settings]).map((x) => x.key);
  assert.deepEqual(keys(plan.sections), ["branch"], "Branch is offered, Missing branch is not, though the node stores a value for it");
  assert.deepEqual(plan.hidden.map((x) => x.key), [], "and it is not behind the 'Add setting' of a hidden area either");
  assert.deepEqual(idle.config, stored, "planning stores nothing and clears nothing");
  const named = planSettings(settings, node({ ...stored, branch: "export-csv" }));
  assert.deepEqual(named.sections[0].shown.map((x) => x.key), ["branch", "branch_missing"], "with a branch both are drawn, the value kept");
  const fresh = planSettings(settings, node({ branch: "export-csv" }));
  assert.deepEqual(fresh.sections[0].available.map((x) => x.key), ["branch_missing"], "with a branch Missing branch is offered in 'Add setting'");
  const supplied = planSettings(settings, node({}), { inherited: (key) => ({ branch: "export-csv" })[key] });
  assert.deepEqual(supplied.sections[0].available.map((x) => x.key), ["branch", "branch_missing"], "a branch of the agent offers it too, though the node sets none");
});

test("a change of the setting a 'set' condition names draws the dialog again", () => {
  const setting = s("branch_missing", { shown_when: { setting: "branch", set: true } });
  assert.equal(dependsOn(setting, "branch"), true);
  assert.equal(dependsOn(setting, "target"), false);
  const more = s("x", { shown_when: { setting: "mode", values: ["a"], and: [{ setting: "branch", set: true }] } });
  assert.deepEqual(["mode", "branch", "other"].map((key) => dependsOn(more, key)), [true, true, false]);
});

test("an empty list the server gives as the default of a list setting is no configuration, whichever list object it is", () => {
  const values = s("input_values", { type: "fields", level: "optional", default: [] });
  assert.equal(isSet(node({ input_values: [] }), values), false, "the server answers a removed setting with its default []: it must not keep the setting shown");
  assert.equal(isSet(node({ input_values: [{ name: "a", type: "text", value: "" }] }), values), true);
  const plan = planSettings([values], node({ input_values: [] }));
  assert.deepEqual(plan.sections[0].available.map((x) => x.key), ["input_values"], "it goes back to the Add setting menu");
  assert.deepEqual(plan.sections[0].shown, []);
  const answer = s("answer_format", { type: "fields", level: "optional", default: null });
  assert.equal(isSet(node({ answer_format: [] }), answer), true, "a list stored where the default is none is a value");
});

test("an optional list setting can be added empty, filled, and taken away again in each state, and reopening does not bring it back", () => {
  const values = s("output_values", { type: "fields", level: "optional", default: [] });
  const keysOf = (plan, list) => plan.sections[0][list].map((x) => x.key);
  // offered, then added and still empty: the layout draws it from `added`, it is no stored value yet
  assert.deepEqual(keysOf(planSettings([values], node({})), "available"), ["output_values"]);
  const added = planSettings([values], node({}), { added: new Set(["output_values"]) });
  assert.deepEqual(keysOf(added, "available"), ["output_values"]);
  // the bin of the added row forgets it: nothing is drawn and it is offered again
  assert.deepEqual(planSettings([values], node({})).sections[0].shown, []);
  // filled: shown by itself, also after saving and reopening (a new node object with the stored rows)
  const rows = [{ name: "count", type: "number", required: true }];
  assert.deepEqual(keysOf(planSettings([values], node({ output_values: rows })), "shown"), ["output_values"]);
  // taken away: the server answers with the default [] (a new array each time), the setting goes back to the menu and stays there on reopening
  for (const answered of [{ output_values: [] }, { output_values: JSON.parse("[]") }]) {
    const reopened = planSettings([values], node(answered));
    assert.deepEqual(keysOf(reopened, "shown"), []);
    assert.deepEqual(keysOf(reopened, "available"), ["output_values"]);
  }
});
