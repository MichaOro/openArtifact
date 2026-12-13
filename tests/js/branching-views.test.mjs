import assert from "node:assert/strict";
import { before, test } from "node:test";
import { installDocument, loadTypes } from "./support.mjs";

const JS = "../../openartifact/static/js/editor/";
const { loadNodeTypes, typeOf, addableIn, switchCaseUsed } = await import(`${JS}node-types.js`);

before(async () => {
  installDocument(["code", "http", "if", "switch", "pencil"]);
  await loadTypes(loadNodeTypes);
});

const node = (kind, config = {}) => ({ id: `${kind}-1`, kind, name: kind, x: 0, y: 0, config });

test("If and Switch come after HTTP in the menu of an action", () => {
  const kinds = addableIn("action").map((t) => t.kind);
  assert.deepEqual(kinds.slice(kinds.indexOf("http")), ["http", "if", "switch", "agent", "set", "github", "postgres", "sqlite", "http_tool", "code_tool", "postgres_tool", "sqlite_tool", "keenable_search", "handover_tool", "mcp_tool", "github_tool", "openartifact_tool", "tavily_tool", "artifact", "context", "split_list", "join_list", "for_each", "repeat", "workbench", "wait_children", "note"]);
});

const condition = (left, operator = "equals", right = "", value_type = "string") => ({ type: "condition", value_type, operator, left, right });
const group = (mode, ...items) => ({ type: "group", mode, items });

test("the If card shows its first condition and how many more there are, as (+N)", () => {
  const view = typeOf("if");
  assert.equal(view.caption(node("if")), "no condition yet", "a new node: the default tree has one empty condition");
  assert.equal(view.caption(node("if", { conditions: group("all", condition("${var.priority}", "equals", "high")) })), "${var.priority} equals high");
  const three = node("if", { conditions: group("all", condition("priority", "equals", "high"), group("any", condition("a", "contains", "b"), condition("5", ">", "3", "number"))) });
  assert.equal(view.caption(three), "priority equals high (+2)");
  assert.equal(view.caption(node("if", { conditions: group("all", condition("${var.n}", "is empty", "ignored")) })), "${var.n} is empty", "no right side for a unary operator");
  assert.equal(view.caption(node("if", { conditions: group("all", condition("", "equals", "x"), condition("a")) })), "no condition yet", "the first one has no value yet");
  assert.equal(view.caption(node("if", { conditions: group("all", group("any", condition("deep", "is true", "", "boolean"))) })), "deep is true", "the first condition is found in a nested group");
  const long = view.caption(node("if", { conditions: group("all", condition("x".repeat(80), "is true", "", "boolean")) }));
  assert.ok(long.length <= 41 && long.endsWith("…"));
});

test("the If node has Pass and Not pass, and On Fail only with the error output; no Yes, No or Else", () => {
  const view = typeOf("if");
  assert.deepEqual(view.outputs.map((p) => view.portLabel(p.name, node("if"))), ["Pass", "Not pass", "On Fail"]);
  assert.equal(view.labelled({ name: "pass" }), true);
  assert.equal(view.isVisible(node("if"), "pass"), true);
  assert.equal(view.isVisible(node("if"), "not_pass"), true);
  assert.equal(view.isVisible(node("if"), "fail"), false, "the error output is not there by default");
  assert.equal(view.isVisible(node("if", { on_failure: "error_output" }), "fail"), true);
  assert.deepEqual(view.outputs.map((p) => p.name).filter((n) => ["yes", "no", "else"].includes(n)), []);
});

const rule = (name, ...items) => ({ id: `r${name}`, name, conditions: group("all", ...(items.length ? items : [condition("${var.tier}", "equals", name)])) });
const outputs = (view, n) => view.outputs.filter((p) => view.isVisible(n, p.name)).map((p) => p.name);

test("the Switch shows the names of its rules as port labels and only the outputs its rules have", () => {
  const view = typeOf("switch");
  const gold = node("switch", { rules: [rule("silver"), rule("  gold "), rule("")] });
  assert.equal(view.portLabel("case_1", gold), "silver");
  assert.equal(view.portLabel("case_2", gold), "gold");
  assert.equal(view.portLabel("case_3", gold), "Case 3", "a rule without a name keeps its default name");
  assert.equal(view.portLabel("case_4", gold), "Case 4", "an output beyond the rules keeps its default name (it is not shown)");
  assert.deepEqual(outputs(view, gold), ["case_1", "case_2", "case_3"], "None is the default fallback: no Else output");
  assert.deepEqual(outputs(view, node("switch", { rules: [rule("a")], fallback: "else" })), ["case_1", "else"]);
  assert.deepEqual(outputs(view, node("switch", { rules: [rule("a")], fallback: "rule", fallback_rule: "ra" })), ["case_1"], "the fallback that is a rule has no output of its own");
  assert.deepEqual(outputs(view, node("switch", { rules: [rule("a")], on_failure: "error_output" })), ["case_1", "fail"]);
  assert.equal(view.portLabel("else", node("switch", { fallback: "else" })), "Else");
  assert.equal(view.portLabel("else", node("switch", { fallback: "else", fallback_name: " Rest " })), "Rest", "the Else output may be named");
  assert.deepEqual(outputs(view, node("switch")), ["case_1"], "a new node has one rule");
});

test("the Switch caption counts the rules and says what happens when none holds", () => {
  const view = typeOf("switch");
  assert.equal(view.caption(node("switch")), "1 rule");
  assert.equal(view.caption(node("switch", { rules: [rule("a"), rule("b"), rule("c")] })), "3 rules");
  assert.equal(view.caption(node("switch", { rules: [rule("a"), rule("b")], fallback: "else" })), "2 rules · Else");
  assert.equal(view.caption(node("switch", { rules: [rule("a"), rule("b")], fallback: "else", fallback_name: "Rest" })), "2 rules · Rest");
  assert.equal(view.caption(node("switch", { rules: [rule("a"), rule("b")], fallback: "rule", fallback_rule: "ra" })), "2 rules · same as a rule");
});

test("the Switch card grows with its visible outputs and no edge may start at a hidden output", () => {
  const view = typeOf("switch");
  assert.equal(view.size(node("switch")).height, 84);
  const full = node("switch", { rules: Array.from({ length: 20 }, (_, n) => rule(`c${n}`)), fallback: "else", on_failure: "error_output" });
  assert.equal(view.size(full).height, 26 * 22 + 20);
  const target = { id: "out-1", kind: "output" };
  assert.equal(view.canFeed(full, "case_20", target, "pass"), true);
  assert.equal(view.canFeed(node("switch"), "case_2", target, "pass"), false);
  assert.equal(view.canFeed(node("switch"), "else", target, "pass"), false, "None is the default: no Else output");
  assert.equal(view.canFeed(node("switch", { fallback: "else" }), "else", target, "pass"), true);
});

test("a Switch output is there when its rule is, counted from the stored rules (the default has one)", () => {
  assert.equal(switchCaseUsed({}, "case_1"), true);
  assert.equal(switchCaseUsed({}, "case_2"), false);
  assert.equal(switchCaseUsed({ rules: [rule("a"), rule("b")] }, "case_2"), true);
  assert.equal(switchCaseUsed({ rules: [rule("a"), rule("b")] }, "case_3"), false);
  assert.equal(switchCaseUsed({ rules: Array.from({ length: 12 }, (_, n) => rule(`c${n}`)) }, "case_12"), true, "more than nine rules: the place has two digits");
  assert.equal(switchCaseUsed({ rules: [rule("a")] }, "else"), false, "only a case output is counted");
});

test("an Edit Fields card names the fields it sets", () => {
  const view = typeOf("set");
  assert.equal(view.caption(node("set")), "no field yet");
  assert.equal(view.caption(node("set", { fields: "priority = high\nvar.score = ${var.x}\nBad = 1\nno equals" })), "priority, score");
  assert.deepEqual(view.outputs.map((p) => p.name), ["pass", "fail"]);
});
