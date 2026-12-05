/* The plans of the artifact dialog's client slots and the field types (ADR-131, addendum 29): made once, nothing imported without a manifest, a
 * foreign function gets the card and the element of its part, one that throws is skipped; a field type is a preset of a built-in type. */
import assert from "node:assert/strict";
import { test } from "node:test";

const parts = await import("../../openartifact/static/js/tasks/dialog-parts.js");
const types = await import("../../openartifact/static/js/artifact-fields/field-types.js");
const model = await import("../../openartifact/static/js/artifact-fields/model.js");

const manifest = (slot, entry) => ({ api: 1, slots: { [slot]: entry } });
const quiet = async (run) => {
  const original = console.error;
  console.error = () => {};
  try {
    return await run();
  } finally {
    console.error = original;
  }
};

test("the slots and their built-in parts are the server's", () => {
  assert.deepEqual([parts.DIALOG_TABS_SLOT, parts.DIALOG_SECTIONS_SLOT, parts.DIALOG_FOOTER_SLOT, parts.RULES_TABS_SLOT], ["openartifact.artifact-dialog.tabs", "openartifact.artifact-dialog.sections", "openartifact.artifact-dialog.footer", "openartifact.card-rules.tabs"]);
  assert.deepEqual(parts.BUILTIN_DIALOG_TABS, ["details", "comments", "history"]);
  assert.deepEqual(parts.BUILTIN_DIALOG_SECTIONS, ["title", "labels", "body", "warning"]);
  assert.equal(types.FIELD_TYPES_SLOT, "openartifact.artifact-fields.field-types");
});

test("without a manifest the dialog's plans are the built-in parts and nothing is called", async () => {
  const plans = await parts.planDialog({}, null);
  assert.deepEqual(plans.tabs.map((p) => [p.key, p.foreign, p.fn]), [["details", false, null], ["comments", false, null], ["history", false, null]]);
  assert.equal(plans.sections.length, 4);
  let called = 0;
  parts.showParts(plans.tabs, { id: "1" }, () => (called += 1), "slot");
  assert.equal(called, 0);
});

test("a foreign tab is planned once and gets the card and its panel; one that throws is skipped", async () => {
  const module = "data:text/javascript,export default (ctx, config) => (task, panel) => { panel.seen = task.id + config.word + ctx.key; };";
  const bad = "data:text/javascript,export default () => () => { throw new Error('boom'); };";
  const entry = { entries: [{ key: "extra", module, config: { word: "-" }, order: 400 }, { key: "bad", module: bad, config: {}, order: 500 }], hidden: [], replaced: {}, order: ["details", "comments", "history", "extra", "bad"] };
  const plans = await parts.planDialog({}, manifest(parts.DIALOG_TABS_SLOT, entry));
  assert.deepEqual(plans.tabs.map((p) => p.key), ["details", "comments", "history", "extra", "bad"]);
  const panels = { extra: {}, bad: {} };
  await quiet(async () => parts.showParts(plans.tabs, { id: "7" }, (key) => panels[key], parts.DIALOG_TABS_SLOT));
  assert.equal(panels.extra.seen, "7-extra");
});

test("a module that cannot be loaded is left out of the plan", async () => {
  const entry = { entries: [{ key: "broken", module: "data:text/javascript,throw new Error('no')", config: {}, order: 900 }], hidden: [], replaced: {}, order: [] };
  const plans = await quiet(() => parts.planDialog({}, manifest(parts.DIALOG_SECTIONS_SLOT, entry)));
  assert.deepEqual(plans.sections.map((p) => p.key), ["title", "labels", "body", "warning"]);
});

test("a hidden built-in section is not in the plan", async () => {
  const plans = await parts.planDialog({}, manifest(parts.DIALOG_SECTIONS_SLOT, { entries: [], hidden: ["labels"], replaced: {}, order: [] }));
  assert.deepEqual(plans.sections.map((p) => p.key), ["title", "body", "warning"]);
});

test("without a manifest no field type is added", async () => {
  assert.deepEqual(await types.planFieldTypes({}, null), []);
});

test("a field type of a module is offered when it is usable: a text value and label, a built-in base, a value that is not taken", async () => {
  const good = "data:text/javascript,export default (ctx) => ({ value: 'pct', label: 'Percent', base: 'number', preset: { min_value: 0, max_value: 100, integer_only: true } });";
  const taken = "data:text/javascript,export default () => ({ value: 'text', label: 'Again', base: 'text' });";
  const odd = "data:text/javascript,export default () => ({ value: 'odd', label: 'Odd', base: 'choice' });";
  const nothing = "data:text/javascript,export default () => null;";
  const entries = [good, taken, odd, nothing].map((module, i) => ({ key: `k${i}`, module, config: {}, order: 100 + i }));
  const found = await types.planFieldTypes({}, manifest(types.FIELD_TYPES_SLOT, { entries, hidden: [], replaced: {}, order: [] }));
  assert.deepEqual(found.map((type) => type.value), ["pct"]);
});

test("choosing a preset type gives the field the base type and the settings of the preset", () => {
  const type = { value: "pct", label: "Percent", base: "number", preset: { min_value: 0, max_value: 100, integer_only: true, default: 50, unknown: 1 } };
  const field = { ...model.blankField("text"), name: "done", label: "Done" };
  const next = model.presetField(field, type);
  assert.equal(next.type, "number");
  assert.deepEqual([next.min_value, next.max_value, next.integer_only, next.default, "unknown" in next], ["0", "100", true, "50", false]);
  assert.deepEqual(model.toWrite(next), { name: "done", label: "Done", kind: "number", default: 50, options: [], multiple: false, min_value: 0, max_value: 100, integer_only: true });
  const select = model.presetField(field, { value: "size", label: "Size", base: "single", preset: { options: ["S", "M"], default: "M" } });
  assert.deepEqual(model.toWrite({ ...select, name: "size", label: "Size" }).options, ["S", "M"]);
});
