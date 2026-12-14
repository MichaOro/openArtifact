/* The end of a failed CLI's output in a step (`data.cli_output_end`): only a failed step shows it, and only text. No browser. */
import assert from "node:assert/strict";
import { test } from "node:test";

await import("../../openartifact/static/js/i18n.js");
globalThis.HTMLDialogElement = class {};
globalThis.document = { createElement: () => ({ dataset: {}, children: [], append() {}, replaceChildren() {} }), getElementById: () => null, querySelector: () => null, addEventListener() {} };

const { cliOutputEnd } = await import("../../openartifact/static/js/tasks/history-step.js");

const END = "ECONNRESET talking to the model\nretrying ${input.x}\n<b>bye</b>";

test("a failed step shows the kept end of the CLI's output exactly as it was kept (no markup, no template)", () => {
  assert.equal(cliOutputEnd({ outcome: "fail", data: { cli_output_end: END } }), END);
});

test("a step that passed shows none, even if its data held a text", () => {
  assert.equal(cliOutputEnd({ outcome: "pass", data: { cli_output_end: END } }), "");
});

test("a failed step without the field, or with a field that is no text, shows none", () => {
  assert.equal(cliOutputEnd({ outcome: "fail", data: {} }), "");
  assert.equal(cliOutputEnd({ outcome: "fail", data: { cli_output_end: { a: 1 } } }), "");
  assert.equal(cliOutputEnd({ outcome: "fail", data: null }), "");
  assert.equal(cliOutputEnd(null), "");
});
