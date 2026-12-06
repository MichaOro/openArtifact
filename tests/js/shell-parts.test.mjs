/* The built-in parts of the shell's two client slots (ADR-131, addendum 24): the lists, and the check main.js runs on its factories. */
import assert from "node:assert/strict";
import { test } from "node:test";

const { BUILTIN_HEADER_TOOLS, BUILTIN_MODULES, HEADER_TOOLS_SLOT, MODULES_SLOT, checkParts } = await import("../../openartifact/static/js/shell-parts.js");
const { planSlot } = await import("../../openartifact/static/js/registry.js");

test("the lists are the server's slots and parts, once each", () => {
  assert.equal(HEADER_TOOLS_SLOT, "openartifact.shell.header-tools");
  assert.equal(MODULES_SLOT, "openartifact.shell.modules");
  assert.deepEqual(BUILTIN_HEADER_TOOLS, ["language", "theme", "signout"]);
  assert.deepEqual(BUILTIN_MODULES, ["stop-banner", "system-overlay", "notifications", "assistant"]);
});

test("checkParts gives the factories back when they are the built-in parts and refuses any other set", () => {
  const factories = { a: () => 1, b: () => 2 };
  assert.equal(checkParts("slot", factories, ["a", "b"]), factories);
  assert.throws(() => checkParts("slot", factories, ["a"]), /are not the built-in parts/);
  assert.throws(() => checkParts("slot", factories, ["b", "a"]), /are not the built-in parts/);
});

test("a built-in the layout hides is not run, the others keep their place", () => {
  const builtins = { "stop-banner": () => 1, "system-overlay": () => 2, assistant: () => 3 };
  const entry = { entries: [], hidden: ["assistant"], replaced: {}, order: ["stop-banner", "system-overlay"] };
  assert.deepEqual(planSlot(builtins, entry).map((part) => part.key), ["stop-banner", "system-overlay"]);
  assert.deepEqual(planSlot(builtins, undefined).map((part) => part.key), ["stop-banner", "system-overlay", "assistant"]);
});
