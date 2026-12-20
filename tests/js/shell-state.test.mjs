/* What the server wrote into the first HTML (static/js/shell-state.js) and who uses it: the STOP state asks for nothing at the page's own opening and asks
 * again at a reconnect. The findings and the missed overview are drawn by DOM components: tests/e2e/test_shell_state_in_the_html.py. */
import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";

const JS = "../../openartifact/static/js/";
const { resetShellState, takeShellState } = await import(`${JS}shell-state.js`);
const { currentStop, followStop, resetStop } = await import(`${JS}components/stop-state.js`);

const realFetch = globalThis.fetch;
const realDocument = globalThis.document;
const realSource = globalThis.EventSource;
let sources;

class FakeSource {
  static CLOSED = 2;
  constructor(url) {
    this.url = url;
    this.readyState = 1;
    this.listeners = {};
    sources.push(this);
  }
  addEventListener(type, fn) {
    this.listeners[type] = fn;
  }
  close() {}
  open() {
    this.listeners.open?.();
  }
}

const STOP = { active: true, since: "2026-12-19T10:00:00Z", available: true, running: 1, aborted: 0 };

let calls;
function page(state) {
  const node = { textContent: JSON.stringify(state), removed: false, remove() { this.removed = true; } };
  globalThis.document = { getElementById: (id) => (id === "shell-state" ? node : null), addEventListener() {}, visibilityState: "visible" };
  return node;
}

beforeEach(() => {
  sources = [];
  calls = [];
  resetShellState();
  resetStop();
  globalThis.EventSource = FakeSource;
  globalThis.fetch = async (url) => {
    calls.push(url);
    return { status: 200, ok: true, json: async () => (String(url).includes("stop") ? { ...STOP, active: false } : []) };
  };
});
afterEach(() => {
  globalThis.fetch = realFetch;
  globalThis.document = realDocument;
  globalThis.EventSource = realSource;
});

test("a part is handed out once, and the block leaves the page", () => {
  const node = page({ stop: STOP, missed: { total: 0, cards: [] } });
  assert.deepEqual(takeShellState("stop"), STOP);
  assert.equal(takeShellState("stop"), null);
  assert.equal(takeShellState("findings"), null); // the server left it out
  assert.deepEqual(takeShellState("missed"), { total: 0, cards: [] });
  assert.equal(node.removed, true);
});

test("a page without a block, or with a broken one, hands out nothing", () => {
  globalThis.document = { getElementById: () => null };
  assert.equal(takeShellState("stop"), null);
  resetShellState();
  globalThis.document = { getElementById: () => ({ textContent: "{nope", remove() {} }) };
  assert.equal(takeShellState("stop"), null);
});

test("STOP is known at once and the first opening of the stream does not read it again, a reconnect does", async () => {
  page({ stop: STOP, stop_mark: "1.1.2026-12-19T10:00:00+00:00" });
  followStop();
  assert.equal(currentStop().active, true);
  // the stream carries the mark the page was written with, so the server can tell what changed since
  assert.equal(sources[0].url, "/api/events?stop=1.1.2026-12-19T10%3A00%3A00%2B00%3A00");
  sources[0].open();
  // what the server sent first because the state had changed between the HTML and the stream is applied, not read
  sources[0].listeners["settings.changed"]({ data: JSON.stringify({ stop: { ...STOP, active: false } }) });
  assert.equal(currentStop().active, false);
  assert.deepEqual(calls, []);
  sources[0].open(); // a reconnect: an event may have been missed
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(calls, ["/api/settings/stop"]);
  assert.equal(currentStop().active, false);
});

test("STOP without a block is read at the first opening, as before", async () => {
  page({});
  followStop();
  assert.equal(currentStop(), null);
  // the page's one stream is already open (an earlier test): the new listener hears the opening at once
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(calls, ["/api/settings/stop"]);
});
