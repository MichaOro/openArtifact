/* The collapsed lanes of the board (tasks/lane-collapse-model.js, card #213, ADR-115): which lanes the server says are folded, and the grid
 * tracks that give a folded lane the width of the collapsed main navigation. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { collapsedOf, trackList } from "../../openartifact/static/js/tasks/lane-collapse-model.js";

test("the folded lanes are the ones the server marks, by key", () => {
  const lanes = [
    { status: "backlog", collapsed: false },
    { status: "in_progress", collapsed: true },
    { status: "done" }, // an answer of an older server: not folded
  ];
  assert.deepEqual([...collapsedOf(lanes)], ["in_progress"]);
});

test("the tracks of the grid: an expanded lane has the board's own width, a collapsed one the width of the collapsed navigation", () => {
  assert.equal(trackList(["a", "b", "c"], new Set()), null, "nothing collapsed: the board's own columns");
  assert.equal(trackList(["a", "b", "c"], new Set(["b"])), "var(--lane-track) var(--lane-collapsed-width) var(--lane-track)");
  assert.equal(trackList(["a", "b"], new Set(["a", "b"])), "var(--lane-collapsed-width) var(--lane-collapsed-width)");
});
