/* The number setting of a group of optional settings: a bound that is not given is no bound (the agent's tool result limit has no upper
 * limit, ADR-170), a bound that is given is set as before. */
import assert from "node:assert/strict";
import { afterEach, test } from "node:test";
import { FakeNode, installDocument, uninstallDocument } from "./support.mjs";

const JS = "../../openartifact/static/js/";

afterEach(() => uninstallDocument());

async function numberInput(options) {
  installDocument([]);
  globalThis.document.createElement = (tag) => new FakeNode(tag);
  const { numberSetting } = await import(`${JS}components/settings-group.js`);
  const setting = numberSetting("tool_result_chars", "Tool result limit", options);
  return { setting, input: setting.create() };
}

test("a number setting without a maximum sets no max on its input and shows the default as the placeholder", async () => {
  const { setting, input } = await numberInput({ min: 500, fallback: 100000, unit: " chars" });
  assert.equal(input.type, "number");
  assert.equal(input.min, 500);
  assert.equal(Object.hasOwn(input, "max"), false, "no max attribute, so a value of a million is not refused by the browser");
  assert.equal(input.placeholder, "100000");
  assert.equal(setting.fallback, "100000 chars");
});

test("a number setting with both bounds sets both", async () => {
  const { input } = await numberInput({ min: 1, max: 500, fallback: 100 });
  assert.equal(input.min, 1);
  assert.equal(input.max, 500);
});

test("a number setting reads what is typed: a million, nothing, or the value it was given", async () => {
  const { setting, input } = await numberInput({ min: 500 });
  input.value = "1000000";
  assert.equal(setting.read(input), 1000000);
  input.value = "  ";
  assert.equal(setting.read(input), null);
  setting.write(input, 250000);
  assert.equal(input.value, 250000);
});
