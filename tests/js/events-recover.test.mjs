/* The shared event stream reopens after it closed for good (tasks/events.js `recover`): in a tab that is hidden at that moment the pause of a hidden
 * tab is decided again, so the new connection does not stay open in the background. EventSource, the document and the timers are stand-ins. */
import assert from "node:assert/strict";
import { afterEach, beforeEach, mock, test } from "node:test";

const { connectEvents } = await import("../../openartifact/static/js/tasks/events.js");
const { HIDDEN_GRACE_MS } = await import("../../openartifact/static/js/tasks/events-pause-model.js");

const real = { EventSource: globalThis.EventSource, document: globalThis.document, fetch: globalThis.fetch };
let sources;
let listeners;
let stop;

class FakeSource {
  static CLOSED = 2;
  constructor(url) {
    this.url = url;
    this.readyState = 1;
    this.closed = false;
    this.on = {};
    sources.push(this);
  }
  addEventListener(type, fn) {
    this.on[type] = fn;
  }
  close() {
    this.closed = true;
    this.readyState = FakeSource.CLOSED;
  }
}

const settle = async () => {
  for (let i = 0; i < 10; i++) await Promise.resolve();
};
const show = (state) => {
  globalThis.document.visibilityState = state;
  for (const fn of listeners) fn();
};

beforeEach(() => {
  mock.timers.enable({ apis: ["setTimeout"] });
  sources = [];
  listeners = [];
  globalThis.EventSource = FakeSource;
  globalThis.fetch = async () => ({ status: 204 }); // the session is good
  globalThis.document = {
    visibilityState: "visible",
    addEventListener: (type, fn) => type === "visibilitychange" && listeners.push(fn),
    removeEventListener: () => {},
  };
  stop = connectEvents({ onEvent() {}, onOpen() {}, onClosed() {} });
});
afterEach(() => {
  stop();
  mock.timers.reset();
  Object.assign(globalThis, real);
});

test("a stream reopened in a hidden tab is closed again after the grace period", async () => {
  assert.equal(sources.length, 1);
  sources[0].readyState = FakeSource.CLOSED;
  sources[0].on.error(); // the stream closed for good: a failed stream is held open, so the hidden tab starts no grace period for it
  await settle();
  show("hidden"); // the tab goes to the background while the reopening waits
  mock.timers.tick(3000); // the pause before the reopening
  assert.equal(sources.length, 2, "the stream is opened again");
  assert.equal(sources[1].closed, false);
  mock.timers.tick(HIDDEN_GRACE_MS);
  assert.equal(sources[1].closed, true, "the hidden tab does not hold the new connection");
});

test("a stream reopened in a visible tab stays open", async () => {
  sources[0].readyState = FakeSource.CLOSED;
  sources[0].on.error();
  await settle();
  mock.timers.tick(3000);
  assert.equal(sources.length, 2);
  mock.timers.tick(HIDDEN_GRACE_MS * 4);
  assert.equal(sources[1].closed, false);
});
