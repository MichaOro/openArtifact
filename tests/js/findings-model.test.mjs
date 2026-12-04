import assert from "node:assert/strict";
import { test } from "node:test";

const m = await import("../../openartifact/static/js/components/findings-model.js");
const shared = await import("../../openartifact/static/js/components/uncontrolled-model.js");

const finding = (over = {}) => ({
  id: "f1",
  code: "unknown_setting",
  severity: "warning",
  subject: "OPENARTIFACT_API_TOCKEN",
  suggestion: "OPENARTIFACT_API_TOKEN",
  message: "OPENARTIFACT_API_TOCKEN is not a setting of OpenArtifact and is ignored. Did you mean OPENARTIFACT_API_TOKEN?",
  first_seen_at: "2026-12-02T10:00:00Z",
  last_seen_at: "2026-12-02T10:00:00Z",
  acknowledged: false,
  acknowledged_at: null,
  ...over,
});

test("only a finding nobody acknowledged is unseen", () => {
  const list = [finding({ id: "a" }), finding({ id: "b", acknowledged: true }), finding({ id: "c" })];
  assert.deepEqual(m.unseenOf(list).map((f) => f.id), ["a", "c"]);
  assert.deepEqual(m.unseenOf(null), []);
  assert.equal(m.shouldBeOpen(list), true);
  assert.equal(m.shouldBeOpen([finding({ acknowledged: true })]), false);
  assert.equal(m.shouldBeOpen([]), false);
});

test("an unknown setting is worded with its name and the suggestion, and says it is ignored", () => {
  const row = m.describe(finding());
  assert.deepEqual(row.headline, { name: "unknown_setting", params: { subject: "OPENARTIFACT_API_TOCKEN" } });
  assert.deepEqual(row.detail, { name: "unknown_suggestion", params: { suggestion: "OPENARTIFACT_API_TOKEN" } });
  const plain = m.describe(finding({ suggestion: null, severity: "notice" }));
  assert.deepEqual(plain.detail, { name: "unknown", params: {} });
});

test("a security warning and a runner directory are worded, an unknown kind falls back to the server's sentence", () => {
  const warning = m.describe(finding({ code: "security_warning", subject: "OPENARTIFACT_ALLOWED_HOSTS", message: "OPENARTIFACT_ALLOWED_HOSTS is empty" }));
  assert.equal(warning.headline.name, "security_warning");
  assert.equal(warning.detail, null, "the sentence of the server is shown as it is");
  assert.equal(m.describe(finding({ code: "security_warning", subject: "" })).headline.name, "security_warning_plain");
  const runner = m.describe(finding({ code: "runner_directory", subject: "/run/openartifact-runner" }));
  assert.deepEqual(runner.headline, { name: "runner_directory", params: { subject: "/run/openartifact-runner" } });
  assert.equal(runner.detail.name, "runner_directory");
  const other = m.describe(finding({ code: "something_new" }));
  assert.equal(other.headline.name, "other");
  assert.equal(other.detail, null);
});

test("a failed cleaning pass has its own headline and shows the server's sentence (card #294)", () => {
  const failed = m.describe(finding({ code: "cleaning_failed", subject: "data cleaning", suggestion: null, message: "The automatic data cleaning failed: OSError: disk full" }));
  assert.deepEqual(failed.headline, { name: "cleaning_failed", params: {} });
  assert.equal(failed.detail, null);
});

test("a loop of card rules has its own headline with the card and shows the server's sentence (card #369)", () => {
  const loop = m.describe(finding({ code: "rule_loop", subject: "#7", suggestion: null, message: "Card #7 was moved 5 times by card rules in a short time" }));
  assert.deepEqual(loop.headline, { name: "rule_loop", params: { subject: "#7" } });
  assert.equal(loop.detail, null);
});

test("a refused distribution has its own headline with its name and shows the server's sentence (ADR-131, add. 10)", () => {
  const refused = m.describe(finding({ code: "distribution_refused", subject: "notes", suggestion: null, message: "The distribution notes 0.1 was refused and is not active: its middleware cannot be built" }));
  assert.deepEqual(refused.headline, { name: "distribution_refused", params: { subject: "notes" } });
  assert.equal(refused.detail, null);
});

test("a distribution that did not start completely has its own headline with its name (ADR-131, add. 15)", () => {
  const failed = m.describe(finding({ code: "distribution_start_failed", subject: "notes", suggestion: null, message: "The distribution notes 0.1 did not start completely: its step 'x' failed to start (RuntimeError)." }));
  assert.deepEqual(failed.headline, { name: "distribution_start_failed", params: { subject: "notes" } });
  assert.equal(failed.detail, null);
});

test("a row keeps what the window shows: severity, subject, the sentence and the time of the first sighting", () => {
  const row = m.rowOf(finding());
  assert.equal(row.id, "f1");
  assert.equal(row.severity, "warning");
  assert.equal(row.subject, "OPENARTIFACT_API_TOCKEN");
  assert.equal(row.message.startsWith("OPENARTIFACT_API_TOCKEN"), true);
  assert.equal(row.seenAt, "2026-12-02T10:00:00Z");
  assert.equal(m.rowOf(finding({ severity: "nonsense" })).severity, "notice", "a severity the window does not know reads as a notice");
});

test("an acknowledgement elsewhere takes the ids out of the list and nothing else", () => {
  const list = [finding({ id: "a" }), finding({ id: "b" })];
  assert.deepEqual(m.without(list, ["a"]).map((f) => f.id), ["b"]);
  assert.deepEqual(m.without(list, undefined).map((f) => f.id), ["a", "b"]);
});

test("the window opens only on the pages that can ask the server, with the arming of the window of the executions", () => {
  assert.equal(m.mayShow("/login"), false);
  assert.equal(m.mayShow("/"), true);
  assert.equal(m.ARM_MS, shared.ARM_MS, "the same delay as the window of ADR-106: one rule, not a copy");
  assert.equal(m.isArmed(null, 1000), false);
  assert.equal(m.isArmed(0, m.ARM_MS), true);
});
