/* The "Files made" block of a Code node's step (ADR-119): path, size and checksum of each file, never the text. No browser: an element is a
 * small object with what the view touches. */
import assert from "node:assert/strict";
import { test } from "node:test";

await import("../../openartifact/static/js/i18n.js"); // before the fake page exists: under Node the English file is the dictionary

/** An element as far as the view touches it: children and text. */
function element(tag) {
  return {
    tag,
    className: "",
    textContent: "",
    dataset: {},
    children: [],
    append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.children = items; },
  };
}
globalThis.HTMLDialogElement = class {};
globalThis.document = { createElement: element, getElementById: () => null, querySelector: () => null, addEventListener() {} };

const { agentStepView, filesView, portName } = await import("../../openartifact/static/js/tasks/history-step.js");

const SHA = "0123456789abcdef".repeat(4);

test("a file is shown by its path, size and the start of its checksum, and nothing else", () => {
  const view = filesView({ files: [{ path: "reports/a.md", size: 2048, sha256: SHA, excerpt: "SECRET TEXT", content: "SECRET TEXT" }] });
  assert.equal(view.children.length, 1, "one line per file, no block for a text");
  const [line] = view.children;
  assert.match(line.textContent, /reports\/a\.md/);
  assert.match(line.textContent, /0123456789ab/);
  assert.doesNotMatch(line.textContent, /SECRET/);
  assert.ok(!JSON.stringify(view).includes("SECRET"), "no excerpt and no content anywhere in the view");
});

test("every file gets its own line and a step without files says that nothing was kept", () => {
  const two = filesView({ files: [{ path: "a.txt", size: 1, sha256: SHA }, { path: "b/c.txt", size: 3, sha256: SHA }] });
  assert.deepEqual(two.children.map((c) => /a\.txt|b\/c\.txt/.exec(c.textContent)?.[0]), ["a.txt", "b/c.txt"]);
  assert.equal(filesView({ files: [] }).children.length, 1);
  assert.equal(filesView(undefined).children.length, 1);
});

test("the step of an agent that handed on its answer as a file shows the file after the request, name and size and checksum only (card #434)", () => {
  const detail = { agent: { name: "Reporter", version: 1 }, settings: {}, turns: [], files: [{ path: "output.md", size: 14531, sha256: SHA, content: "SECRET TEXT" }] };
  const view = agentStepView(detail);
  const text = JSON.stringify(view);
  assert.match(text, /output\.md/);
  assert.match(text, /0123456789ab/);
  assert.ok(!text.includes("SECRET"), "never the text of the file");
  assert.ok(view.children.length > 1, "the request is still shown");
  assert.equal(agentStepView({ ...detail, files: undefined }).children.length, view.children.length - 1, "no files, no extra block");
});

test("a step names the port it left by; the Pass and Not pass of an If are words of their own, the others keep On Pass (card #450)", () => {
  assert.equal(portName({ kind: "if", port: "pass" }), "Pass");
  assert.equal(portName({ kind: "if", port: "not_pass" }), "Not pass");
  assert.equal(portName({ kind: "if", port: "fail" }), "On Fail");
  assert.equal(portName({ kind: "code", port: "pass" }), "On Pass");
  assert.equal(portName({ kind: "switch", port: "case_2" }), "Case 2");
  assert.equal(portName({ kind: "switch", port: "else" }), "Else");
  assert.equal(portName({ kind: "switch", port: "case_12" }), "Case 12", "more than nine rules");
  assert.equal(portName({ kind: "switch", port: "case_2", data: { cases: [{ case: "case_1", name: "Gold" }, { case: "case_2", name: "Silver" }] } }), "Silver", "the name the rule had in the run");
  assert.equal(portName({ kind: "switch", port: "case_2", data: { cases: [{ case: "case_2", name: "" }] } }), "Case 2", "a rule without a name");
  assert.equal(portName({ kind: "switch", port: "none" }), "None: the action ends here");
  assert.equal(portName({ kind: "if", port: "yes" }), "yes", "the old names are not known any more");
});
