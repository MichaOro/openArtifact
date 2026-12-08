import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

/* The Artifact node has two shapes of settings in one manifest (ADR-154). Every configuration a real installation had stored
 * (tests/fixtures/artifact-stored-configs.json, also read by tests/test_artifact_node_shapes.py) must show the same caption and the same
 * settings as before, and none of the second shape; a node without an operation is drawn with the second shape only. */

const JS = "../../openartifact/static/js/editor/";
const { renderCaption } = await import(`${JS}caption.js`);
const { FUNCTIONS } = await import(`${JS}view-functions.js`);
const { planSettings } = await import(`${JS}settings-plan.js`);
const { t } = await import("../../openartifact/static/js/i18n.js");

const read = (path) => JSON.parse(readFileSync(new URL(path, import.meta.url), "utf8"));
const STORED = read("../fixtures/artifact-stored-configs.json");
const kind = read("../fixtures/node-types.json").find((k) => k.kind === "artifact");
/** The caption template of the node before the second shape (the manifest said it as a template). */
const OLD_TEMPLATE = "{operation|default:Get comments}{?operation=Delete artifact&!allow_delete: (off)}{?operation=Update artifact&target=Another artifact: · another card}{?operation=Archive artifact&target=Another artifact: · another card}";
/** The settings of the node before and the defaults they had: what the editor holds for a node of the first shape. */
const OLD_DEFAULTS = { resource: "Comment", operation: "Get comments", target: "This artifact", target_card: "", changes: [], allow_delete: false, limit: 20, max_chars: 800, max_total: 3500, text: "", on_failure: "fail", retry: null };
const SECOND = ["operator", "object", "range", "count", "chars", "total", "field_name", "which_card", "card_number"];
const node = (config) => ({ id: "n", kind: "artifact", name: "Artifact", config });

/** The settings the node showed before (from its old conditions), for the values of a node of the first shape. */
function oldKeys(config) {
  const c = { ...OLD_DEFAULTS, ...config };
  const keys = ["resource", "operation"];
  if (["Update artifact", "Archive artifact"].includes(c.operation)) keys.push("target");
  if (["Update artifact", "Archive artifact"].includes(c.operation) && c.target === "Another artifact") keys.push("target_card");
  if (["Create artifact", "Update artifact"].includes(c.operation)) keys.push("changes");
  if (c.operation === "Delete artifact") keys.push("allow_delete");
  if (c.operation === "Get comments") keys.push("limit", "max_chars", "max_total");
  if (["Add comment", "Ask the user", "Ask yes or no"].includes(c.operation)) keys.push("text");
  return keys.sort();
}

function shownKeys(config) {
  const plan = planSettings(kind.settings, node(config));
  return plan.sections.flatMap((s) => [...s.core, ...s.shown, ...s.available, ...s.advanced.settings]).map((s) => s.key).sort();
}

test("there are the 34 stored configurations of a real installation, all with an operation", () => {
  assert.equal(STORED.length, 34);
  assert.ok(STORED.every((c) => typeof c.operation === "string" && c.operation));
});

test("every stored configuration has the caption it had", () => {
  const caption = FUNCTIONS.caption.artifact_summary;
  for (const stored of STORED) {
    for (const config of [stored, { ...OLD_DEFAULTS, ...stored }]) {
      assert.equal(caption(node(config)), renderCaption(OLD_TEMPLATE, node(config)), JSON.stringify(stored).slice(0, 80));
    }
  }
  const another = { operation: "Update artifact", target: "Another artifact" };
  assert.equal(caption(node(another)), "Update artifact · another card");
  assert.equal(caption(node({ operation: "Archive artifact", target: "Another artifact" })), "Archive artifact · another card");
  assert.equal(caption(node({ operation: "Delete artifact" })), "Delete artifact (off)");
  assert.equal(caption(node({ operation: "Delete artifact", allow_delete: true })), "Delete artifact");
  assert.equal(t("editor.view_functions.artifact_off") !== undefined, true);
});

test("every stored configuration shows the settings it showed and none of the second shape", () => {
  for (const stored of STORED) {
    for (const config of [stored, { ...OLD_DEFAULTS, ...stored }]) {
      const keys = shownKeys(config);
      assert.deepEqual(keys, oldKeys(config), JSON.stringify(stored).slice(0, 80));
      assert.ok(!keys.some((k) => SECOND.includes(k)));
    }
  }
});

test("a node without an operation is drawn with the second shape and shows nothing of the first", () => {
  const keys = shownKeys({});
  assert.deepEqual(keys, ["chars", "count", "object", "operator", "range", "total", "which_card"]);
  assert.deepEqual(shownKeys({ operator: "Get", object: "Body" }), ["object", "operator", "which_card"]);
  assert.deepEqual(shownKeys({ object: "Artifact field", which_card: "Another artifact" }), ["card_number", "field_name", "object", "operator", "which_card"]);
  assert.deepEqual(shownKeys({ object: "Comment", range: "All" }), ["chars", "object", "operator", "range", "total", "which_card"]);
  assert.equal(shownKeys({ operation: null }).includes("operation"), false, "a stored null is no operation");
});

test("a node of the second shape says what it does", () => {
  const caption = FUNCTIONS.caption.artifact_summary;
  assert.equal(caption(node({})), "Get · Comment");
  assert.equal(caption(node({ object: "Body" })), "Get · Body");
  assert.equal(caption(node({ operator: "Get", object: "Artifact field", which_card: "Another artifact" })), `Get · Artifact field · ${t("editor.view_functions.artifact_another_card")}`);
});

test("the resource offered follows the operator and the first shape's operation follows its resource, as before", () => {
  const object = kind.settings.find((s) => s.key === "object");
  assert.deepEqual(object.options_by.map.Get, object.options);
  assert.deepEqual(kind.settings.find((s) => s.key === "operator").options, ["Get"]);
  assert.deepEqual(kind.settings.find((s) => s.key === "operation").options_by.map.Comment, ["Get comments", "Add comment", "Ask the user", "Ask yes or no"]);
});
