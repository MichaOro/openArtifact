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
const { makesCard, available } = await import(`${JS}changes-model.js`);

const read = (path) => JSON.parse(readFileSync(new URL(path, import.meta.url), "utf8"));
const STORED = read("../fixtures/artifact-stored-configs.json");
const kind = read("../fixtures/node-types.json").find((k) => k.kind === "artifact");
/** The caption template of the node before the second shape (the manifest said it as a template). */
const OLD_TEMPLATE = "{operation|default:Get comments}{?operation=Delete artifact&!allow_delete: (off)}{?operation=Update artifact&target=Another artifact: · another card}{?operation=Archive artifact&target=Another artifact: · another card}";
/** The settings of the node before and the defaults they had: what the editor holds for a node of the first shape. */
const OLD_DEFAULTS = { resource: "Comment", operation: "Get comments", target: "This artifact", target_card: "", changes: [], allow_delete: false, limit: 20, max_chars: 800, max_total: 3500, text: "", on_failure: "fail", retry: null };
const SECOND = ["operator", "object", "range", "count", "chars", "total", "field_name", "which_card", "card_number", "pinned", "allow_deleting"];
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
  assert.deepEqual(object.options_by.map.Get, object.options.filter((name) => name !== "Card" && name !== "Processing"), "Card is a resource of Create only and Processing of Start only (ADR-182); every other one can be read");
  assert.deepEqual(kind.settings.find((s) => s.key === "operator").options, ["Get", "Create", "Update", "Remove", "Archive", "Delete", "Start", "Wake"]);
  assert.deepEqual(kind.settings.find((s) => s.key === "operation").options_by.map.Comment, ["Get comments", "Add comment", "Ask the user", "Ask yes or no"]);
});

/* Create and Remove (ADR-155) */

test("Create is offered for a comment, a label and a card, and Remove for a label", () => {
  const object = kind.settings.find((s) => s.key === "object");
  assert.deepEqual(object.options_by.map.Create, ["Comment", "Label", "Card"]);
  assert.deepEqual(object.options_by.map.Remove, ["Label"]);
  assert.ok(object.options.includes("Card"));
});

test("each operation shows the settings it needs and nothing of the first shape", () => {
  assert.deepEqual(shownKeys({ operator: "Create", object: "Comment" }), ["object", "operator", "value", "write_as"]);
  assert.deepEqual(shownKeys({ operator: "Create", object: "Comment", write_as: "Question" }), ["object", "operator", "value", "write_as"]);
  assert.deepEqual(shownKeys({ operator: "Create", object: "Label" }), ["object", "operator", "value"]);
  assert.deepEqual(shownKeys({ operator: "Create", object: "Card" }), ["new_card", "object", "operator"]);
  assert.deepEqual(shownKeys({ operator: "Remove", object: "Label" }), ["object", "operator", "value", "which_card"]);
  assert.deepEqual(shownKeys({ operator: "Remove", object: "Label", which_card: "Another artifact" }), ["card_number", "object", "operator", "value", "which_card"]);
  assert.deepEqual(shownKeys({ operator: "Create", object: "Label", which_card: "Another artifact" }), ["object", "operator", "value"], "a label is put on this card only: the choice of card is not drawn");
});

test("every setting of the second shape says it is for a node without an operation", () => {
  for (const key of ["write_as", "value", "new_card"]) {
    const setting = kind.settings.find((s) => s.key === key);
    const clauses = [setting.shown_when, ...(setting.shown_when.and ?? [])];
    assert.ok(clauses.some((c) => c.setting === "operation" && c.values.length === 1 && c.values[0] === null), key);
  }
});

test("the caption of Create and Remove says the operation, a question as what it is written as", () => {
  const caption = FUNCTIONS.caption.artifact_summary;
  assert.equal(caption(node({ operator: "Create", object: "Comment" })), "Create · Comment");
  assert.equal(caption(node({ operator: "Create", object: "Comment", write_as: "Comment" })), "Create · Comment");
  assert.equal(caption(node({ operator: "Create", object: "Comment", write_as: "Question" })), "Create · Question");
  assert.equal(caption(node({ operator: "Create", object: "Comment", write_as: "Yes or no" })), "Create · Yes or no");
  assert.equal(caption(node({ operator: "Create", object: "Label" })), "Create · Label");
  assert.equal(caption(node({ operator: "Create", object: "Card" })), "Create · Card");
  assert.equal(caption(node({ operator: "Remove", object: "Label" })), "Remove · Label");
  const another = ` · ${t("editor.view_functions.artifact_another_card")}`;
  assert.equal(caption(node({ operator: "Remove", object: "Label", which_card: "Another artifact" })), `Remove · Label${another}`);
  assert.equal(caption(node({ operator: "Create", object: "Label", which_card: "Another artifact" })), "Create · Label", "a left-over choice of card is not what the node does");
  assert.equal(caption(node({ operator: "Create", object: "Comment", write_as: "Question", operation: "Add comment" })), "Add comment", "the first shape is told by its operation");
});

test("the list of New card offers only what a new card can take, as the list of Create artifact does", () => {
  assert.equal(makesCard("new_card", { operator: "Create", object: "Card" }), true);
  assert.equal(makesCard("changes", { operation: "Create artifact" }), true);
  assert.equal(makesCard("changes", { operation: "Update artifact" }), false);
  assert.equal(makesCard("changes", undefined), false);
  const specs = read("../fixtures/node-types.json").find((k) => k.kind === "artifact").settings.find((s) => s.key === "new_card").changes;
  const keys = (creating) => available([], specs, creating).map((s) => s.key);
  assert.ok(!keys(true).includes("archive") && !keys(true).includes("remove_label") && keys(true).includes("title"));
  assert.ok(keys(false).includes("archive"));
});

/* Update (ADR-156) */

test("Update is offered for seven resources and each shows the settings it needs", () => {
  const object = kind.settings.find((s) => s.key === "object");
  assert.deepEqual(object.options_by.map.Update, ["Body", "Title", "Status", "Lane", "Parent", "Artifact field", "Pin"]);
  for (const resource of ["Body", "Title", "Status", "Lane", "Parent"]) {
    assert.deepEqual(shownKeys({ operator: "Update", object: resource }), ["object", "operator", "value", "which_card"], resource);
  }
  assert.deepEqual(shownKeys({ operator: "Update", object: "Artifact field" }), ["field_name", "object", "operator", "value", "which_card"]);
  assert.deepEqual(shownKeys({ operator: "Update", object: "Pin" }), ["object", "operator", "pinned", "which_card"], "a pin is a switch: no value");
  assert.deepEqual(shownKeys({ operator: "Update", object: "Body", which_card: "Another artifact" }), ["card_number", "object", "operator", "value", "which_card"]);
  assert.deepEqual(shownKeys({ operator: "Get", object: "Pin" }), ["object", "operator", "which_card"], "reading a pin shows no switch");
  assert.deepEqual(shownKeys({ operator: "Remove", object: "Label" }), ["object", "operator", "value", "which_card"]);
});

test("the pin switch says it is for a node without an operation", () => {
  const setting = kind.settings.find((s) => s.key === "pinned");
  assert.equal(setting.default, true);
  const clauses = [setting.shown_when, ...(setting.shown_when.and ?? [])];
  assert.ok(clauses.some((c) => c.setting === "operation" && c.values.length === 1 && c.values[0] === null));
});

test("the caption of Update says what is updated and on which card", () => {
  const caption = FUNCTIONS.caption.artifact_summary;
  assert.equal(caption(node({ operator: "Update", object: "Body" })), "Update · Body");
  assert.equal(caption(node({ operator: "Update", object: "Artifact field" })), "Update · Artifact field");
  const another = ` · ${t("editor.view_functions.artifact_another_card")}`;
  assert.equal(caption(node({ operator: "Update", object: "Title", which_card: "Another artifact" })), `Update · Title${another}`);
  assert.equal(caption(node({ operator: "Update", object: "Pin", operation: "Update artifact" })), "Update artifact", "the first shape is told by its operation");
});

/* Archive and Delete (ADR-157) */

test("Archive and Delete are offered for a card and show the choice of card; only Delete shows its switch", () => {
  const object = kind.settings.find((s) => s.key === "object");
  assert.deepEqual(object.options_by.map.Archive, ["Card"]);
  assert.deepEqual(object.options_by.map.Delete, ["Card"]);
  assert.deepEqual(shownKeys({ operator: "Archive", object: "Card" }), ["object", "operator", "which_card"]);
  assert.deepEqual(shownKeys({ operator: "Archive", object: "Card", which_card: "Another artifact" }), ["card_number", "object", "operator", "which_card"]);
  assert.deepEqual(shownKeys({ operator: "Delete", object: "Card" }), ["allow_deleting", "object", "operator", "which_card"]);
  assert.deepEqual(shownKeys({ operator: "Delete", object: "Card", which_card: "Another artifact" }), ["allow_deleting", "card_number", "object", "operator", "which_card"]);
  assert.deepEqual(shownKeys({ operator: "Update", object: "Pin" }), ["object", "operator", "pinned", "which_card"], "the switch is not drawn for another operator");
});

test("the switch of Delete is the second shape's own: a node of the first shape shows its own and not this one", () => {
  const setting = kind.settings.find((s) => s.key === "allow_deleting");
  assert.equal(setting.default, false);
  assert.equal(setting.type, "switch");
  assert.ok(shownKeys({ operation: "Delete artifact" }).includes("allow_delete"));
  assert.ok(!shownKeys({ operation: "Delete artifact" }).includes("allow_deleting"));
});

test("the caption of Delete says it is off until the switch is on, and Archive and Delete say which card", () => {
  const caption = FUNCTIONS.caption.artifact_summary;
  const another = ` · ${t("editor.view_functions.artifact_another_card")}`;
  const off = ` ${t("editor.view_functions.artifact_off")}`;
  assert.equal(caption(node({ operator: "Archive", object: "Card" })), "Archive · Card");
  assert.equal(caption(node({ operator: "Archive", object: "Card", which_card: "Another artifact" })), `Archive · Card${another}`);
  assert.equal(caption(node({ operator: "Delete", object: "Card" })), `Delete · Card${off}`);
  assert.equal(caption(node({ operator: "Delete", object: "Card", allow_deleting: true })), "Delete · Card");
  assert.equal(caption(node({ operator: "Delete", object: "Card", allow_deleting: true, which_card: "Another artifact" })), `Delete · Card${another}`);
  assert.equal(caption(node({ operator: "Delete", object: "Card", which_card: "Another artifact" })), `Delete · Card${off}${another}`);
  assert.equal(caption(node({ operator: "Delete", object: "Card", allow_delete: true })), `Delete · Card${off}`, "the first shape's switch does not turn the second shape on");
  assert.equal(caption(node({ operator: "Delete", object: "Card", operation: "Delete artifact" })), "Delete artifact (off)", "the first shape is told by its operation");
});

/* The family of a card (ADR-182): Get Children, Start Processing, Wake Parent */

test("Get is offered for the children, Start for the processing of another card and Wake for the parent", () => {
  const object = kind.settings.find((s) => s.key === "object");
  assert.deepEqual(object.options_by.map.Get.slice(-1), ["Children"]);
  assert.deepEqual(object.options_by.map.Start, ["Processing"]);
  assert.deepEqual(object.options_by.map.Wake, ["Parent"]);
  assert.deepEqual(shownKeys({ operator: "Get", object: "Children" }), ["object", "operator", "which_card"], "it reads this card or another one");
});

test("Start names the card to start; Wake offers the place where the parent goes on and no choice of card", () => {
  assert.deepEqual(shownKeys({ operator: "Start", object: "Processing" }), ["object", "operator", "which_card"]);
  assert.deepEqual(shownKeys({ operator: "Start", object: "Processing", which_card: "Another artifact" }), ["card_number", "object", "operator", "which_card"]);
  assert.deepEqual(shownKeys({ operator: "Wake", object: "Parent" }), ["object", "operator", "place_action", "place_pipeline", "place_stage"], "it goes from the card of the run to its parent: no card to choose");
  assert.ok(!shownKeys({ operator: "Get", object: "Children" }).includes("place_pipeline"));
});

test("the caption of Start says which card, and Wake and Get Children say what they are", () => {
  const caption = FUNCTIONS.caption.artifact_summary;
  const another = ` · ${t("editor.view_functions.artifact_another_card")}`;
  assert.equal(caption(node({ operator: "Start", object: "Processing", which_card: "Another artifact" })), `Start · Processing${another}`);
  assert.equal(caption(node({ operator: "Wake", object: "Parent" })), "Wake · Parent");
  assert.equal(caption(node({ operator: "Get", object: "Children" })), "Get · Children");
});
