/* The state of the assistant panel (assistant/panel-model.js, card #273): open or closed in this tab, and the "not configured" decision. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const JS = "../../openartifact/static/js/";
const { OPEN_KEY, notConfigured, readOpen, writeOpen } = await import(`${JS}assistant/panel-model.js`);

/** A stand-in for sessionStorage. */
function memory(initial = {}) {
  const data = new Map(Object.entries(initial));
  return { getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, String(v)), data };
}

test("the key is the one the shell script reads before first paint", () => {
  assert.equal(OPEN_KEY, "oa.assistant.open");
  const theme = readFileSync(new URL(`${JS}theme.js`, import.meta.url), "utf8");
  assert.match(theme, /assistantOpen: "oa\.assistant\.open"/);
  const early = readFileSync(new URL(`${JS}assistant/early.js`, import.meta.url), "utf8");
  assert.match(early, /keys\.assistantOpen/);
});

test("nothing stored means closed; what was written is read back", () => {
  const storage = memory();
  assert.equal(readOpen(storage), false);
  writeOpen(storage, true);
  assert.equal(storage.data.get(OPEN_KEY), "1");
  assert.equal(readOpen(storage), true);
  writeOpen(storage, false);
  assert.equal(storage.data.get(OPEN_KEY), "0");
  assert.equal(readOpen(storage), false);
});

test("anything but the stored 1 is closed", () => {
  assert.equal(readOpen(memory({ [OPEN_KEY]: "true" })), false);
  assert.equal(readOpen(memory({ [OPEN_KEY]: "" })), false);
});

test("a storage that is missing or throws never breaks the panel", () => {
  const broken = {
    getItem() {
      throw new Error("blocked");
    },
    setItem() {
      throw new Error("blocked");
    },
  };
  assert.equal(readOpen(broken), false);
  assert.doesNotThrow(() => writeOpen(broken, true));
  assert.equal(readOpen(undefined), false);
  assert.doesNotThrow(() => writeOpen(undefined, true));
});

test("the notice shows without a provider, without a model, or with a problem; not when the choice resolves", () => {
  const ok = { current: { provider_id: "p1", model: "large", problems: [] } };
  assert.equal(notConfigured(ok), false);
  assert.equal(notConfigured({ current: { provider_id: null, model: null, problems: [] } }), true);
  assert.equal(notConfigured({ current: { provider_id: "p1", model: null, problems: [] } }), true);
  assert.equal(notConfigured({ current: { provider_id: null, model: "large", problems: [] } }), true);
  assert.equal(notConfigured({ current: { provider_id: "p1", model: "large", problems: ["the model is not enabled"] } }), true);
});

test("an answer that was not read decides nothing", () => {
  assert.equal(notConfigured(null), false);
  assert.equal(notConfigured({}), false);
});
