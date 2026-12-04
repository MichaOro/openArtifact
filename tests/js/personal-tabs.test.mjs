/* The built-in tabs of Settings > Personal as a client slot (ADR-131, addendum 20): the list is the one the server's region has
 * (tests/test_page_modules.py reads it from here); the slot id is the region's. */
import assert from "node:assert/strict";
import { test } from "node:test";

const { BUILTIN_TABS, TABS_SLOT } = await import("../../openartifact/static/js/settings/personal-tabs.js");

test("the built-in tabs are the five of the page, once each, in the page's order", () => {
  assert.deepEqual(BUILTIN_TABS, ["general", "storage", "execution", "runtimes", "assistant"]);
  assert.equal(new Set(BUILTIN_TABS).size, BUILTIN_TABS.length);
  assert.equal(TABS_SLOT, "openartifact.settings.tabs");
});
