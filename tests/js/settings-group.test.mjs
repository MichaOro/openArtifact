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

// ── a setting that needs another one (the branch setting "If the branch does not exist" needs the Branch, ADR-183) ──

/** A node with the few calls the group makes on its root, its rows and its menu. */
class Node extends FakeNode {
  constructor(tag) {
    super(tag);
    this.listeners = {};
    this.removed = false;
  }

  addEventListener(name, listener) {
    (this.listeners[name] ??= []).push(listener);
  }

  insertBefore(row) {
    this.children.push(row);
  }

  remove() {
    this.removed = true;
  }

  focus() {}
}

function groupOf(settings) {
  installDocument(["trash", "plus"]);
  globalThis.window = { addEventListener() {} };
  globalThis.document.createElement = (tag) => new Node(tag);
  globalThis.document.addEventListener = () => {};
  globalThis.document.body = new Node("body");
  const root = new Node("div");
  for (const name of ["data-settings-add", "data-settings-fields", "data-settings-empty"]) {
    const part = new Node("div");
    part.setAttribute(name, "");
    root.append(part);
  }
  return { root, settings };
}

const setting = (key, extra = {}) => ({
  key,
  label: key.toUpperCase(),
  create: () => Object.assign(new Node("input"), { value: "" }),
  read: (control) => control.value || null,
  write: (control, value) => (control.value = value),
  ...extra,
});

async function openGroup(settings) {
  const { root } = groupOf(settings);
  const { SettingsGroup } = await import(`${JS}components/settings-group.js`);
  let changes = 0;
  const group = new SettingsGroup(root, settings, { onChange: () => (changes += 1) });
  let offered = null;
  group.menu = { toggle: (_button, items) => (offered = items.map((item) => item.label)) };
  const offer = () => {
    offered = null;
    group.addButton.listeners.click[0]();
    return offered;
  };
  return { group, offer, changes: () => changes };
}

test("a setting that needs another is offered only once that one is added, and the button is off when nothing else can be added", async () => {
  const { group, offer } = await openGroup([setting("branch"), setting("branch_missing", { needs: "branch" })]);
  assert.deepEqual(offer(), ["BRANCH"], "the dependent setting is not offered before the one it needs");
  group.add("branch");
  assert.deepEqual(offer(), ["BRANCH_MISSING"]);
  group.add("branch_missing");
  assert.equal(group.addButton.disabled, true, "both are added: nothing left to offer");
  assert.equal(offer(), null);
});

test("removing the setting another needs offers it again, so the button stays on", async () => {
  const { group } = await openGroup([setting("branch_missing", { needs: "branch" }), setting("branch")]);
  assert.equal(group.addButton.disabled, false, "the Branch can be added");
  group.add("branch");
  group.add("branch_missing");
  group.remove("branch");
  assert.equal(group.has("branch_missing"), false);
  assert.equal(group.addButton.disabled, false, "the Branch is offered again");
});

test("removing the setting that another needs takes the other with it and tells the caller once", async () => {
  const { group, changes } = await openGroup([setting("branch"), setting("branch_missing", { needs: "branch" })]);
  group.add("branch");
  group.add("branch_missing");
  group.control("branch_missing").value = "fail";
  const before = changes();
  group.remove("branch");
  assert.deepEqual([group.has("branch"), group.has("branch_missing")], [false, false]);
  assert.deepEqual(group.read(), { branch: null, branch_missing: null }, "the value that needed the Branch is not kept");
  assert.equal(changes() - before, 1);
});

test("a stored value of a setting whose need is not added is still shown: a configured value is never hidden", async () => {
  const { group } = await openGroup([setting("branch"), setting("branch_missing", { needs: "branch" })]);
  group.load({ branch: null, branch_missing: "fail" });
  assert.equal(group.has("branch_missing"), true);
  assert.deepEqual(group.read(), { branch: null, branch_missing: "fail" });
});

// ── a setting that is offered only while a condition of the caller holds (the settings of the model source in the runtime card, ADR-184) ──

test("a setting with a condition is offered only while it holds, and a setting that is added stays when it stops holding", async () => {
  let source = "own";
  const { group, offer } = await openGroup([setting("ext_secret", { when: () => source === "own" }), setting("provider_id", { when: () => source === "maintained" }), setting("model")]);
  assert.deepEqual(offer(), ["EXT_SECRET", "MODEL"]);
  group.add("ext_secret");
  source = "maintained";
  group.refresh();
  assert.deepEqual(offer(), ["PROVIDER_ID", "MODEL"], "the other source's setting is offered, the first one is no longer");
  assert.equal(group.has("ext_secret"), true, "what is added is not removed by the condition: the caller drops it when the source changes");
  assert.equal(group.read().ext_secret, null, "its value is empty: not set");
});

test("the button is off when nothing is offered under the condition, and on again after refresh when it holds", async () => {
  let open = false;
  const { group } = await openGroup([setting("only", { when: () => open })]);
  assert.equal(group.addButton.disabled, true);
  open = true;
  group.refresh();
  assert.equal(group.addButton.disabled, false);
});
