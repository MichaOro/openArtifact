import assert from "node:assert/strict";
import { test } from "node:test";

const { Filters } = await import("../../openartifact/static/js/executions/filters.js");

const NOW = Date.parse("2026-03-10T12:00:00Z");

test("ended by the system and not acknowledged live in the URL, ask the API for end_cause and acknowledged, and count as a filter (ADR-105)", () => {
  const ended = Filters.fromSearch("?ended=system");
  assert.equal(ended.ended, true);
  assert.equal(ended.unseen, false);
  assert.equal(ended.activeCount, 1);
  assert.equal(ended.toSearch(), "?ended=system");
  assert.equal(ended.toQuery().get("end_cause"), "any");
  assert.equal(ended.toQuery().get("acknowledged"), null);
  // "not acknowledged yet" is a kind of "ended by the system": it implies it
  const unseen = Filters.fromSearch("?unseen=1");
  assert.equal(unseen.ended, true);
  assert.equal(unseen.toSearch(), "?ended=system&unseen=1");
  assert.equal(unseen.toQuery().get("acknowledged"), "false");
  assert.equal(unseen.activeCount, 1, "one kind of filter, not two");
  assert.equal(new Filters().toSearch(), "");
});

test("an event about an execution fits ended by the system only when it has an end_cause, and not acknowledged only while it is unseen", () => {
  const system = { status: "stopped", end_cause: "restart", acknowledged: false, started_by: "user", started_at: "2026-03-10T11:00:00Z" };
  const user = { ...system, end_cause: null };
  const seen = { ...system, acknowledged: true };
  const ended = Filters.fromSearch("?ended=system");
  assert.equal(ended.mayInclude(system, NOW), true);
  assert.equal(ended.mayInclude(user, NOW), false);
  assert.equal(ended.mayInclude(seen, NOW), true, "ended by the system includes the acknowledged ones");
  const unseen = Filters.fromSearch("?unseen=1");
  assert.equal(unseen.mayInclude(seen, NOW), false);
  assert.equal(unseen.mayInclude(system, NOW), true);
});
