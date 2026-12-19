/* The collapsed lanes of the board (tasks/lane-collapse-model.js, card #213, ADR-115): which lanes the server says are folded. The widths are CSS (tests/e2e/test_lane_collapse.py). */
import assert from "node:assert/strict";
import { test } from "node:test";

import { collapsedOf } from "../../openartifact/static/js/tasks/lane-collapse-model.js";

test("the folded lanes are the ones the server marks, by id", () => {
  const lanes = [
    { id: "backlog", collapsed: false },
    { id: "in_progress", collapsed: true },
    { id: "done" }, // an answer of an older server: not folded
  ];
  assert.deepEqual([...collapsedOf(lanes)], ["in_progress"]);
});
