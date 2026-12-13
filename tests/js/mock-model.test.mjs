import assert from "node:assert/strict";
import { test } from "node:test";

const JS = "../../openartifact/static/js/editor/";
const { formOf, mockActive, mockOfResult, mockOfStep, mockable, parseData, payloadOf, promptFilesOf } = await import(`${JS}mock-model.js`);

test("only a node that leaves a result of its own takes a mock", () => {
  assert.equal(mockable({ produces_result: true }, { kind: "http" }), true);
  assert.equal(mockable({ produces_result: true }, { kind: "if" }), false, "it chooses a connector, it has no result to hand over");
  assert.equal(mockable({ produces_result: true }, { kind: "timer" }), false);
  assert.equal(mockable({ produces_result: false }, { kind: "trigger" }), false);
});

test("the pin shows only while the mock is switched on", () => {
  assert.equal(mockActive({ mock: { enabled: true } }), true);
  assert.equal(mockActive({ mock: { enabled: false } }), false);
  assert.equal(mockActive({ mock: null }), false);
});

test("a node without a mock starts as a passing, empty result that is switched off", () => {
  assert.deepEqual(formOf({ mock: null }), { enabled: false, outcome: "pass", output: "", data: "", reason: "", error_kind: "", files: [] });
});

test("the data text is a JSON object: empty is {}, anything else is told in a plain key", () => {
  assert.deepEqual(parseData("  "), { value: {} });
  assert.deepEqual(parseData('{"id": 7}'), { value: { id: 7 } });
  assert.deepEqual(parseData("{id: 7"), { error: "invalid" });
  assert.deepEqual(parseData("[1, 2]"), { error: "not_object" });
  assert.deepEqual(parseData("7"), { error: "not_object" });
});

test("a form with bad data sends nothing; a good one becomes the body", () => {
  assert.deepEqual(payloadOf({ enabled: true, outcome: "pass", output: "", data: "nope", reason: "" }), { error: "invalid" });
  assert.deepEqual(payloadOf({ enabled: true, outcome: "fail", output: "o", data: '{"a": 1}', reason: "r" }), { mock: { enabled: true, outcome: "fail", output: "o", data: { a: 1 }, reason: "r", files: [] } });
});

test("the result of the last run and a kept step become a switched-on mock without the marks of a dry run", () => {
  assert.deepEqual(mockOfResult({ outcome: "pass", output: "x", data: { id: 1 }, reason: "" }), { enabled: true, outcome: "pass", output: "x", data: { id: 1 }, reason: "", error_kind: "", files: [] });
  const step = { outcome: "fail", output: "boom", reason: "no", data: { code: 500, mock: true, dry_run: true } };
  assert.deepEqual(mockOfStep(step), { enabled: true, outcome: "fail", output: "boom", data: { code: 500 }, reason: "no", error_kind: "", files: [] });
});

test("the keyword of a failure (ADR-112) travels with a failing mock only, from the form, the last run and a kept step", () => {
  const form = { enabled: true, outcome: "fail", output: "", data: "", reason: "r", error_kind: "timeout" };
  assert.equal(payloadOf(form).mock.error_kind, "timeout");
  assert.equal("error_kind" in payloadOf({ ...form, outcome: "pass" }).mock, false, "a pass has no failure to name");
  assert.equal("error_kind" in payloadOf({ ...form, error_kind: "" }).mock, false, "unnamed: the server says unknown");
  assert.equal(formOf({ mock: { outcome: "fail", error_kind: "not_found" } }).error_kind, "not_found");
  assert.equal(mockOfResult({ outcome: "fail", error_kind: "timeout" }).error_kind, "timeout");
  assert.equal(mockOfStep({ outcome: "fail", error_kind: "refused" }).error_kind, "refused");
});

test("the files of a mock (ADR-172) go from the stored mock into the form and the body, as copies", () => {
  const stored = { mock: { enabled: true, files: [{ path: "report.md", content: "text" }] } };
  const form = formOf(stored);
  assert.deepEqual(form.files, [{ path: "report.md", content: "text" }]);
  form.files[0].content = "changed";
  assert.equal(stored.mock.files[0].content, "text", "the form never changes the stored mock");
  assert.deepEqual(payloadOf({ ...form, data: "" }).mock.files, [{ path: "report.md", content: "changed" }]);
  assert.deepEqual(payloadOf({ enabled: true, outcome: "pass", output: "", data: "", reason: "" }).mock.files, [], "no files: the server drops the key");
});

test("the prompts of an agent step are the files a mock takes from the last run and from a kept step", () => {
  const detail = { system_prompt: "be brief", user_prompt: "", tries: [] };
  assert.deepEqual(promptFilesOf(detail), [{ path: "system_prompt.md", content: "be brief" }]);
  assert.deepEqual(promptFilesOf(null), []);
  assert.deepEqual(mockOfStep({ outcome: "pass", detail: { user_prompt: "do it" } }).files, [{ path: "user_prompt.md", content: "do it" }]);
  assert.deepEqual(mockOfResult({ outcome: "pass", files: [{ path: "user_prompt.md", content: "x" }] }).files, [{ path: "user_prompt.md", content: "x" }]);
});
