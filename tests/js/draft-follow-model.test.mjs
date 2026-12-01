/* What the open editor does with `definition.changed` (static/js/editor/draft-follow-model.js, card #255). */
import assert from "node:assert/strict";
import { test } from "node:test";

import { OWN_WINDOW_MS, decide, isForGraph, isOwnChange } from "../../openartifact/static/js/editor/draft-follow-model.js";

test("only a change of this pipeline or action is for the editor", () => {
  assert.equal(isForGraph({ object_type: "action", object_id: "a1" }, "action", "a1"), true);
  assert.equal(isForGraph({ object_type: "action", object_id: "a2" }, "action", "a1"), false);
  assert.equal(isForGraph({ object_type: "pipeline", object_id: "a1" }, "action", "a1"), false);
  assert.equal(isForGraph({ object_type: "guard", object_id: "a1" }, "action", "a1"), false);
});

test("a write in flight, or one that ended a moment ago, makes an event the editor's own", () => {
  assert.equal(isOwnChange({ pending: 1, last: 0 }, 1_000_000), true);
  assert.equal(isOwnChange({ pending: 0, last: 1_000_000 - OWN_WINDOW_MS + 1 }, 1_000_000), true);
  assert.equal(isOwnChange({ pending: 0, last: 1_000_000 - OWN_WINDOW_MS }, 1_000_000), false);
  assert.equal(isOwnChange({ pending: 0, last: 0 }, 1_000_000), false);
});

test("own change: nothing; foreign change: reload when idle, ask when busy", () => {
  assert.equal(decide({ own: true, busy: false }), "ignore");
  assert.equal(decide({ own: true, busy: true }), "ignore");
  assert.equal(decide({ own: false, busy: false }), "reload");
  assert.equal(decide({ own: false, busy: true }), "ask");
});
