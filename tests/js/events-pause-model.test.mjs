/* When a tab in the background lets go of the event stream: the decision (events-pause-model.js) and its use by the shared connection
 * (events.js). Nothing here waits: the timer, the visibility and the connection are stand-ins. */
import assert from "node:assert/strict";
import { afterEach, test } from "node:test";

const JS = "../../openartifact/static/js/";
const { HIDDEN_GRACE_MS, createStreamPause } = await import(`${JS}tasks/events-pause-model.js`);

/** A clock that runs a timer only when the test says so. */
function fakeTimers() {
  const timers = new Map();
  let next = 1;
  return {
    setTimer: (fn, ms) => (timers.set(next, { fn, ms }), next++),
    clearTimer: (id) => timers.delete(id),
    pending: () => [...timers.values()],
    fire() {
      const [id, timer] = [...timers].at(0) ?? [];
      if (id === undefined) return false;
      timers.delete(id);
      timer.fn();
      return true;
    },
  };
}

function rule(overrides = {}) {
  const state = { hidden: false, keep: false, log: [] };
  const timers = fakeTimers();
  const pause = createStreamPause({
    hidden: () => state.hidden,
    keepOpen: () => state.keep,
    pause: () => state.log.push("pause"),
    resume: () => state.log.push("resume"),
    setTimer: timers.setTimer,
    clearTimer: timers.clearTimer,
    ...overrides,
  });
  return { state, timers, pause };
}

test("the grace period is 15 seconds", () => {
  assert.equal(HIDDEN_GRACE_MS, 15_000);
});

test("a tab that is visible never pauses and never starts a timer", () => {
  const { state, timers, pause } = rule();
  pause.sync();
  pause.sync();
  assert.deepEqual(timers.pending(), []);
  assert.deepEqual(state.log, []);
  assert.equal(pause.paused, false);
});

test("a hidden tab pauses once the grace period has passed, not before", () => {
  const { state, timers, pause } = rule();
  state.hidden = true;
  pause.sync();
  assert.deepEqual(timers.pending().map((t) => t.ms), [HIDDEN_GRACE_MS]);
  assert.deepEqual(state.log, [], "still open during the grace period");
  pause.sync(); // a second change of the page does not start a second timer
  assert.equal(timers.pending().length, 1);
  timers.fire();
  assert.deepEqual(state.log, ["pause"]);
  assert.equal(pause.paused, true);
});

test("a tab that is shown again within the grace period keeps its stream and resumes nothing", () => {
  const { state, timers, pause } = rule();
  state.hidden = true;
  pause.sync();
  state.hidden = false;
  pause.sync();
  assert.deepEqual(timers.pending(), []);
  assert.deepEqual(state.log, []);
});

test("a tab that is shown after the pause resumes once", () => {
  const { state, timers, pause } = rule();
  state.hidden = true;
  pause.sync();
  timers.fire();
  state.hidden = false;
  pause.sync();
  pause.sync();
  assert.deepEqual(state.log, ["pause", "resume"]);
  assert.equal(pause.paused, false);
  state.hidden = true; // and the next time in the background starts a new grace period
  pause.sync();
  assert.equal(timers.pending().length, 1);
});

test("the timer that fires when the tab has become visible meanwhile does nothing", () => {
  const { state, timers, pause } = rule();
  state.hidden = true;
  pause.sync();
  state.hidden = false; // no visibilitychange reached the rule
  timers.fire();
  assert.deepEqual(state.log, []);
  assert.equal(pause.paused, false);
});

test("a caller that needs the stream keeps it open while hidden, and the pause comes when it has gone", () => {
  const { state, timers, pause } = rule();
  state.hidden = true;
  state.keep = true;
  pause.sync();
  assert.deepEqual(timers.pending(), [], "no timer while something needs the stream");
  state.keep = false;
  pause.sync();
  assert.equal(timers.pending().length, 1);
  timers.fire();
  assert.deepEqual(state.log, ["pause"]);
});

test("a caller that needs the stream and joins during the grace period or after the pause", () => {
  const { state, timers, pause } = rule();
  state.hidden = true;
  pause.sync();
  state.keep = true;
  pause.sync();
  assert.deepEqual(timers.pending(), [], "the grace period is cancelled");
  state.keep = false;
  pause.sync();
  timers.fire();
  state.keep = true;
  pause.sync();
  assert.deepEqual(state.log, ["pause", "resume"], "a paused stream opens again for it, though the tab is hidden");
});

test("stop cancels the timer and forgets the pause without resuming", () => {
  const { state, timers, pause } = rule();
  state.hidden = true;
  pause.sync();
  pause.stop();
  assert.deepEqual(timers.pending(), []);
  // stop ends the rule: a later sync must not start anything
  pause.sync();
  assert.deepEqual(timers.pending(), []);
  assert.deepEqual(state.log, []);
});

// ── the shared connection ──

class FakeEventSource {
  static CLOSED = 2;
  static all = [];
  static get last() {
    return FakeEventSource.all.at(-1);
  }
  constructor(url) {
    this.url = url;
    this.readyState = 1;
    this.listeners = new Map();
    this.closed = false;
    FakeEventSource.all.push(this);
  }
  addEventListener(type, handler) {
    this.listeners.set(type, handler);
  }
  close() {
    this.closed = true;
    this.readyState = FakeEventSource.CLOSED;
  }
}

const realTimers = { setTimeout: globalThis.setTimeout, clearTimeout: globalThis.clearTimeout };

/** A page: its visibility, the listeners of visibilitychange and the timers of the connection (run by the test). */
function installPage(visibility = "visible") {
  const handlers = new Set();
  const timers = fakeTimers();
  const page = {
    visibilityState: visibility,
    addEventListener: (type, fn) => type === "visibilitychange" && handlers.add(fn),
    removeEventListener: (type, fn) => type === "visibilitychange" && handlers.delete(fn),
    listeners: () => handlers.size,
    show(state) {
      page.visibilityState = state;
      for (const fn of [...handlers]) fn();
    },
    timers,
  };
  globalThis.document = page;
  globalThis.EventSource = FakeEventSource;
  globalThis.setTimeout = (fn, ms) => timers.setTimer(fn, ms);
  globalThis.clearTimeout = (id) => timers.clearTimer(id);
  return page;
}

afterEach(() => {
  delete globalThis.document;
  delete globalThis.EventSource;
  Object.assign(globalThis, realTimers);
  FakeEventSource.all = [];
});

/** events.js is loaded fresh for each test: its connection is module state. */
async function freshEvents() {
  return import(`${JS}tasks/events.js?pause=${Math.random()}`);
}

test("events: a hidden tab closes the shared stream after the grace period and opens it again when shown, every caller hears onOpen again and none onClosed", async () => {
  const page = installPage();
  const { connectEvents } = await freshEvents();
  const calls = { a: { open: 0, closed: 0, seen: [] }, b: { open: 0, closed: 0, seen: [] } };
  const make = (name) => ({ onEvent: (t, d) => calls[name].seen.push([t, d]), onOpen: () => (calls[name].open += 1), onClosed: () => (calls[name].closed += 1) });
  const stopA = connectEvents(make("a"));
  const stopB = connectEvents(make("b"));
  const first = FakeEventSource.last;
  first.listeners.get("open")();
  assert.deepEqual([calls.a.open, calls.b.open], [1, 1]);

  page.show("hidden");
  assert.equal(first.closed, false, "open during the grace period");
  assert.equal(page.timers.pending().length, 1);
  assert.equal(page.timers.pending()[0].ms, 15_000);
  page.timers.fire();
  assert.equal(first.closed, true);
  assert.equal(FakeEventSource.all.length, 1, "nothing is opened while hidden");
  assert.deepEqual([calls.a.closed, calls.b.closed], [0, 0], "the pause is not a failure");

  page.show("visible");
  assert.equal(FakeEventSource.all.length, 2);
  const second = FakeEventSource.last;
  assert.equal(second.url, "/api/events");
  second.listeners.get("open")();
  assert.deepEqual([calls.a.open, calls.b.open], [2, 2], "each caller resyncs from the REST API");
  second.listeners.get("task.created")({ data: '{"id":"1"}' });
  assert.deepEqual(calls.a.seen, [["task.created", { id: "1" }]], "the listeners stayed registered");
  assert.deepEqual([calls.a.closed, calls.b.closed], [0, 0]);

  stopA();
  assert.equal(second.closed, false);
  stopB();
  assert.equal(second.closed, true);
  assert.equal(page.listeners(), 0, "the last caller that goes takes the page listener with it");
});

test("events: a tab that was never hidden behaves as before", async () => {
  const page = installPage();
  const { connectEvents } = await freshEvents();
  const stop = connectEvents({ onEvent() {}, onOpen() {} });
  FakeEventSource.last.listeners.get("open")();
  page.show("visible");
  assert.deepEqual(page.timers.pending(), []);
  assert.equal(FakeEventSource.all.length, 1);
  assert.equal(FakeEventSource.last.closed, false);
  stop();
});

test("events: a page opened in a hidden tab opens the stream and lets the same rule close it", async () => {
  const page = installPage("hidden");
  const { connectEvents } = await freshEvents();
  const stop = connectEvents({ onEvent() {}, onOpen() {} });
  const source = FakeEventSource.last;
  assert.equal(source.closed, false);
  assert.equal(page.timers.pending().length, 1);
  page.timers.fire();
  assert.equal(source.closed, true);
  stop();
});

test("events: a caller that joins a paused stream hears onOpen when the stream is back, not before", async () => {
  const page = installPage();
  const { connectEvents } = await freshEvents();
  const stopFirst = connectEvents({ onEvent() {}, onOpen() {} });
  FakeEventSource.last.listeners.get("open")();
  page.show("hidden");
  page.timers.fire();
  let opened = 0;
  const stopLate = connectEvents({ onEvent() {}, onOpen: () => (opened += 1) });
  await Promise.resolve();
  assert.equal(opened, 0);
  page.show("visible");
  FakeEventSource.last.listeners.get("open")();
  assert.equal(opened, 1);
  stopFirst();
  stopLate();
});

test("events: a caller with keepOpen holds the stream while the tab is hidden", async () => {
  const page = installPage();
  const { connectEvents } = await freshEvents();
  const stopPlain = connectEvents({ onEvent() {}, onOpen() {} });
  const stopKeeper = connectEvents({ onEvent() {}, onOpen() {}, keepOpen: true });
  const source = FakeEventSource.last;
  source.listeners.get("open")();
  page.show("hidden");
  assert.deepEqual(page.timers.pending(), []);
  stopKeeper(); // the keeper goes while hidden: the rule starts its grace period then
  assert.equal(page.timers.pending().length, 1);
  page.timers.fire();
  assert.equal(source.closed, true);
  stopPlain();
});

test("events: a stream that failed for good is not opened again by a change of visibility", async () => {
  const page = installPage();
  const { connectEvents } = await freshEvents();
  let closed = 0;
  const stop = connectEvents({ onEvent() {}, onOpen() {}, onClosed: () => (closed += 1) });
  FakeEventSource.last.readyState = FakeEventSource.CLOSED;
  FakeEventSource.last.listeners.get("error")();
  assert.equal(closed, 1);
  page.show("hidden");
  assert.deepEqual(page.timers.pending(), []);
  page.show("visible");
  assert.equal(FakeEventSource.all.length, 1);
  stop();
});

test("events: a custom URL is not paused", async () => {
  const page = installPage();
  const { connectEvents } = await freshEvents();
  const stop = connectEvents({ onEvent() {}, onOpen() {}, url: "/other" });
  page.show("hidden");
  assert.equal(page.listeners(), 0);
  assert.deepEqual(page.timers.pending(), []);
  assert.equal(FakeEventSource.last.closed, false);
  stop();
});

test("the editor's followers cannot resync, so they keep the stream open in a hidden tab", async () => {
  const page = installPage();
  const { followContracts, followDraftChanges, followGraphChanges } = await import(`${JS}editor/error-output-sync.js`);
  const stops = [followGraphChanges("g", () => {}), followDraftChanges("pipeline", "g", () => {}), followContracts(() => {})];
  const source = FakeEventSource.last;
  source.listeners.get("open")();
  page.show("hidden");
  assert.deepEqual(page.timers.pending(), []);
  stops.forEach((stop) => stop());
  assert.equal(source.closed, true);
});
