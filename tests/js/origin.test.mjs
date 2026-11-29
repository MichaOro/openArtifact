import assert from "node:assert/strict";
import { test } from "node:test";

const o = await import("../../openartifact/static/js/components/origin.js");

test("the origin `user` is the person at the screen (User), the others keep their names, an unknown one is shown as it is", () => {
  assert.deepEqual(["user", "api", "mcp", "system"].map(o.originLabel), ["User", "API", "MCP", "System"]);
  assert.equal(o.originLabel("cron"), "cron");
  assert.equal(o.originLabel(null), "");
});

test("a version says by whom it was published, a rollback also from which version", () => {
  assert.equal(o.publishedBy({ published_via: "user", source_number: null }), "Published by User");
  assert.equal(o.publishedBy({ published_via: "api" }), "Published by API");
  assert.equal(o.publishedBy({ published_via: "mcp", source_number: 2 }), "Rollback to version 2, published by MCP");
});

test("a channel's generic name in a card's history reads as the channel, a person or a token keeps its name", () => {
  assert.equal(o.channelName("user"), "User");
  assert.equal(o.channelName("api"), "API");
  assert.equal(o.channelName("You"), "You", "the person is not a channel");
  assert.equal(o.channelName("opencode"), "opencode", "a token's own name stays");
  assert.equal(o.channelName("constructor"), "constructor", "no name of the prototype is a channel");
});
