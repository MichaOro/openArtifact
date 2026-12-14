/* What a step of an external agent says of the relay (agents/relay-model.js, ADR-184 section 9, row 7): one line with the counters the application kept, in the
 * facts of the step's detail; nothing for a step that used no relay. No browser: an element is a small object with what the view touches. */
import assert from "node:assert/strict";
import { test } from "node:test";

await import("../../openartifact/static/js/i18n.js"); // before the fake page exists: under Node the English file is the dictionary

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

const { relayLine } = await import("../../openartifact/static/js/agents/relay-model.js");
const { agentStepView } = await import("../../openartifact/static/js/tasks/history-step.js");

const USED = { requests: 12, refused: 1, bytes_in: 4300, bytes_out: 1_153_434 };
const EXTERNAL = { agent: { name: "Coder", version: 4 }, provider: { id: "p1", name: "LiteLLM", interface: "openai_chat" }, model: "m", runtime: "opencode", cli_version: "1.19.6", settings: {}, overrides: {} };
const lines = (view) => view.children.map((child) => child.textContent);

test("the line names the requests, the refusals and the bytes sent and received, in sizes for reading", () => {
  assert.equal(relayLine(USED), "Relay: 12 requests, 1 refused, 4.2 KiB sent, 1.1 MiB received");
});

test("one request is a request, and a run that asked for nothing says so in numbers (the relay was there, nothing went through it)", () => {
  assert.equal(relayLine({ requests: 1, refused: 0, bytes_in: 10, bytes_out: 20 }), "Relay: 1 request, 0 refused, 10 B sent, 20 B received");
  assert.equal(relayLine({ requests: 0, refused: 0, bytes_in: 0, bytes_out: 0 }), "Relay: 0 requests, 0 refused, 0 B sent, 0 B received");
});

test("a step that used no relay has no line, whatever else its detail holds", () => {
  for (const none of [undefined, null, "", 0, "x", []]) assert.equal(relayLine(none), "", String(none));
  assert.ok(!lines(agentStepView(EXTERNAL)).some((text) => text.startsWith("Relay:")), "an own connection has no relay line");
});

test("numbers that are missing or wrong count as none, and nothing else of the object is shown", () => {
  assert.equal(relayLine({ requests: "many", refused: -3, bytes_in: null, token: "oar_SECRET" }), "Relay: 0 requests, 0 refused, 0 B sent, 0 B received");
});

test("the detail of a step shows the line once, in the facts, after the provider and the runtime, and the step otherwise looks as it did", () => {
  const without = lines(agentStepView(EXTERNAL));
  const withRelay = lines(agentStepView({ ...EXTERNAL, relay: USED }));
  assert.equal(withRelay.filter((text) => text.startsWith("Relay:")).length, 1);
  assert.deepEqual(withRelay.filter((text) => !text.startsWith("Relay:")), without, "the other lines are the same");
  const facts = withRelay[0];
  assert.match(facts, /Provider: LiteLLM/);
  assert.equal(withRelay.indexOf("Relay: 12 requests, 1 refused, 4.2 KiB sent, 1.1 MiB received"), 1, "right under the line of the facts");
});
