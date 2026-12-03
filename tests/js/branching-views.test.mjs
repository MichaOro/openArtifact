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
  assert.deepEqual(kinds.slice(kinds.indexOf("http")), ["http", "if", "switch", "agent", "set", "github", "postgres", "sqlite", "http_tool", "code_tool", "postgres_tool", "sqlite_tool", "keenable_search", "handover_tool", "mcp_tool", "github_tool", "openartifact_tool", "tavily_tool", "artifact", "context", "split_list", "join_list", "for_each", "repeat", "workbench", "note"]);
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

test("the Switch shows case values as port labels and hides the ports of empty cases", () => {
  const view = typeOf("switch");
  const gold = node("switch", { value: "${var.tier}", case_1: "silver", case_2: " gold ", case_4: "  " });
  assert.equal(view.portLabel("case_1", gold), "silver");
  assert.equal(view.portLabel("case_2", gold), "gold");
  assert.equal(view.portLabel("case_3", gold), "Case 3", "an unused case keeps its default name");
  assert.deepEqual(view.outputs.filter((p) => view.isVisible(gold, p.name)).map((p) => p.name), ["case_1", "case_2", "else"]);
  assert.equal(view.caption(gold), "${var.tier} · 2 cases");
  assert.equal(view.caption(node("switch")), "no value yet · 0 cases");
  assert.equal(view.caption(node("switch", { value: "v", case_1: "a" })), "v · 1 case");
});

test("the Switch card grows with its visible outputs and no edge may start at a hidden case", () => {
  const view = typeOf("switch");
  assert.equal(view.size(node("switch")).height, 84);
  const full = node("switch", Object.fromEntries([1, 2, 3, 4, 5, 6].map((n) => [`case_${n}`, `c${n}`])));
  assert.equal(view.size(full).height, 26 * 7 + 20);
  const target = { id: "out-1", kind: "output" };
  assert.equal(view.canFeed(full, "case_6", target, "pass"), true);
  assert.equal(view.canFeed(node("switch"), "case_6", target, "pass"), false);
  assert.equal(view.canFeed(node("switch"), "else", target, "pass"), true);
});

test("a Switch case is used with a value or with an operator that needs none, like the server says", () => {
  assert.equal(switchCaseUsed({ case_1: "x" }, "case_1"), true);
  assert.equal(switchCaseUsed({ case_1: "  " }, "case_1"), false);
  assert.equal(switchCaseUsed({}, "case_1"), false);
  assert.equal(switchCaseUsed({ case_operator_2: "is empty" }, "case_2"), true);
  assert.equal(switchCaseUsed({ case_operator_2: "contains" }, "case_2"), false);
});

test("a Switch case shows its operator before the value unless it is equals", () => {
  const view = typeOf("switch");
  const rules = node("switch", {
    value: "${var.score}",
    case_1: "90",
    case_operator_1: "greater or equal",
    case_2: "urgent",
    case_operator_2: "contains",
    case_operator_3: "is empty",
    case_4: "gold",
  });
  assert.deepEqual([1, 2, 3, 4].map((n) => view.portLabel(`case_${n}`, rules)), ["≥ 90", "contains urgent", "is empty", "gold"]);
  assert.deepEqual(view.outputs.filter((p) => view.isVisible(rules, p.name)).map((p) => p.name), ["case_1", "case_2", "case_3", "case_4", "else"]);
  assert.equal(view.groupUsed(rules, "Case 3"), true);
  assert.equal(view.groupUsed(rules, "Case 5"), false);
  assert.equal(view.groupUsed(rules, "Something else"), null);
  const target = { id: "out-1", kind: "output" };
  assert.equal(view.canFeed(rules, "case_3", target, "pass"), true);
});

test("an Edit Fields card names the fields it sets", () => {
  const view = typeOf("set");
  assert.equal(view.caption(node("set")), "no field yet");
  assert.equal(view.caption(node("set", { fields: "priority = high\nvar.score = ${var.x}\nBad = 1\nno equals" })), "priority, score");
  assert.deepEqual(view.outputs.map((p) => p.name), ["pass", "fail"]);
});
