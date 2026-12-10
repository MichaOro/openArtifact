/* What a step says of its fallback model (agents/fallback-model.js, ADR-173): the one line, the model of a round, and that a step without a
 * fallback that answered looks as before. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { agentFacts } from "../../openartifact/static/js/agents/model.js";
import { fallbackLine, fallbackNotice, modelName, roundModel } from "../../openartifact/static/js/agents/fallback-model.js";
import { mockOfResult, mockOfStep } from "../../openartifact/static/js/editor/mock-model.js";
import { roundsFromDetail } from "../../openartifact/static/js/execution/trace-model.js";

const SWITCHED = {
  provider: "Backup",
  model: "backup",
  fallback_used: true,
  fallback: [{ provider: "Local", model: "main", error_kind: "timeout", reason: "Timeout after 60 s (gave up after 2 attempts)" }],
};

test("a step whose fallback answered names the model that answered and the one that was skipped with its reason", () => {
  assert.equal(fallbackLine(SWITCHED), "Fallback used: Backup/backup answered because Local/main failed (Timeout after 60 s (gave up after 2 attempts))");
  assert.deepEqual(fallbackNotice(SWITCHED), { answered: "Backup/backup", skipped: [{ model: "Local/main", reason: "Timeout after 60 s (gave up after 2 attempts)" }] });
});

test("the main model is never named as the one that answered", () => {
  const line = fallbackLine(SWITCHED);
  assert.ok(line.startsWith("Fallback used: Backup/backup answered"), line);
  assert.ok(!line.includes("Local/main answered"), line);
});

test("several skipped models are all listed", () => {
  const line = fallbackLine({ ...SWITCHED, fallback: [...SWITCHED.fallback, { provider: "Mid", model: "m", reason: "HTTP 503: down" }] });
  assert.match(line, /because Local\/main failed \(.*\); Mid\/m failed \(HTTP 503: down\)$/);
});

test("a step without a fallback, or whose fallback did not answer, has no line", () => {
  assert.equal(fallbackLine({ provider: "Local", model: "main", usage: null }), "", "an agent without a fallback");
  assert.equal(fallbackLine({ provider: "Local", model: "main", fallback_used: false }), "", "an agent with a fallback that was not needed");
  assert.equal(fallbackLine({ ...SWITCHED, provider: "Local", model: "main" }), "", "the fallback failed too: the model on record is the skipped one, nobody answered");
  assert.equal(fallbackLine(null), "");
  assert.equal(fallbackLine({ fallback: [] }), "");
});

test("a long reason is cut in the line with an ellipsis", () => {
  const line = fallbackLine({ ...SWITCHED, fallback: [{ provider: "Local", model: "main", reason: "x".repeat(500) }] });
  assert.equal(line, `Fallback used: Backup/backup answered because Local/main failed (${"x".repeat(199)}…)`);
});

test("the detail of a step names its provider as an object", () => {
  assert.equal(fallbackLine({ provider: { name: "Backup" }, model: "backup", fallback: SWITCHED.fallback }), fallbackLine(SWITCHED));
});

test("the facts of an agent step show the line instead of the model, and the old model fact when nothing switched", () => {
  assert.deepEqual(agentFacts(SWITCHED), [fallbackLine(SWITCHED)]);
  assert.deepEqual(agentFacts({ provider: "Local", model: "main", fallback_used: false }), ["Local: main"]);
  assert.deepEqual(agentFacts({ provider: "Local", model: "main" }), ["Local: main"]);
});

test("a model is named provider/model, and a round names its own model only when the step has a fallback", () => {
  assert.equal(modelName("Local", "main"), "Local/main");
  assert.equal(modelName(null, "main"), "main");
  assert.equal(roundModel({ provider: "Backup", model: "backup" }), "Backup/backup");
  assert.equal(roundModel({ attempts: [] }), null);
  const [first, second] = roundsFromDetail({
    turns: [
      { provider: "Local", model: "main", attempts: [{ number: 1, model: "Local/main", error: "Timeout after 60 s" }], tool_calls: [] },
      { provider: "Backup", model: "backup", attempts: [{ number: 1, model: "Backup/backup" }], tool_calls: [] },
    ],
  });
  assert.deepEqual([first.model, second.model], ["Local/main", "Backup/backup"], "the round before the switch names the main model");
  assert.equal(first.attempts[0].model, "Local/main");
  assert.equal(roundsFromDetail({ turns: [{ attempts: [{ number: 1 }], tool_calls: [] }] })[0].model, null, "a step of an agent without a fallback has no model on its rounds");
});

test("a mock taken from a step or from the last run keeps the fallback fields, so a dry run can replay a fallback", () => {
  const step = { outcome: "pass", output: "ok", data: { ...SWITCHED, mock: true, dry_run: true }, detail: {} };
  const { fallback, fallback_used: used, provider } = mockOfStep(step).data;
  assert.deepEqual([fallback, used, provider], [SWITCHED.fallback, true, "Backup"]);
  assert.equal(mockOfStep(step).data.mock, undefined, "only the marks of a dry run are dropped");
  assert.deepEqual(mockOfResult({ outcome: "pass", output: "ok", data: SWITCHED }).data, SWITCHED);
  assert.equal(fallbackLine(mockOfResult({ outcome: "pass", output: "ok", data: SWITCHED }).data), fallbackLine(SWITCHED), "the replayed step shows the same line");
});
