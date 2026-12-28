/* The client's reaction to a lost session (ADR-194 5.4): a 401 anywhere wipes this tab and goes to the sign-in; the event stream that closes
 * and a tab that becomes visible ask the server once (`GET /api/session`) and a 401 there does the same. Nothing waits: the answers of the
 * server are the ones each test hands over. */
import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";

const JS = "../../openartifact/static/js/";
/** http.js remembers that it has gone to the sign-in (once per page): each test loads its own copy. */
const freshHttp = () => import(`${JS}http.js?t=${Math.random()}`);
const { checkSession, wipeAll, wipeLocal } = await import(`${JS}wipe.js`);

const realFetch = globalThis.fetch;
let page;
let questions;
beforeEach(() => {
  page = { wiped: 0, replaced: [] };
  questions = [];
  globalThis.window = {
    location: { pathname: "/pipelines/flow", search: "?q=secret", replace: (url) => page.replaced.push(url) },
    OpenArtifact: { storage: { wipe: () => (page.wiped += 1) } },
  };
});
afterEach(() => {
  globalThis.fetch = realFetch;
  delete globalThis.window;
  delete globalThis.document;
  delete globalThis.EventSource;
});

/** fetch whose answers the test gives one by one: `held[i].resolve({status})` or `.reject()`. */
function hold() {
  const held = [];
  globalThis.fetch = (url, options) => {
    questions.push([url, options]);
    return new Promise((resolve, reject) => held.push({ resolve, reject }));
  };
  return held;
}
const flush = () => new Promise((resolve) => setImmediate(resolve));

test("wipeAll wipes this tab and replaces the page by the sign-in with the path only; wipeLocal stays on the page", () => {
  wipeLocal("test");
  assert.deepEqual([page.wiped, page.replaced], [1, []]);
  wipeAll("test");
  assert.deepEqual([page.wiped, page.replaced], [2, ["/login?next=%2Fpipelines%2Fflow"]]);
});

test("a 401 of a request wipes the session keys of the tab before it goes to the sign-in", async () => {
  const { request } = await freshHttp();
  globalThis.fetch = async () => ({ status: 401, ok: false });
  await assert.rejects(request("/api/x"), (error) => error.status === 401);
  assert.equal(page.wiped, 1);
  assert.deepEqual(page.replaced, ["/login?next=%2Fpipelines%2Fflow"]);
});

test("fetchChecked takes a 401 the same way and returns every other answer as it is", async () => {
  const { fetchChecked } = await freshHttp();
  globalThis.fetch = async () => ({ status: 500, ok: false });
  assert.equal((await fetchChecked("/api/x")).status, 500);
  assert.equal(page.wiped, 0);
  globalThis.fetch = async () => ({ status: 401, ok: false });
  await assert.rejects(fetchChecked("/api/x"), (error) => error.status === 401);
  assert.deepEqual([page.wiped, page.replaced.length], [1, 1]);
});

test("checkSession asks GET /api/session past the HTTP cache; 204 changes nothing; 401 wipes and goes to the sign-in", async () => {
  const held = hold();
  const first = checkSession();
  assert.equal(JSON.stringify(questions[0]), JSON.stringify(["/api/session", { cache: "no-store", credentials: "same-origin" }]));
  held[0].resolve({ status: 204 });
  await first;
  assert.deepEqual([page.wiped, page.replaced], [0, []]);
  const second = checkSession();
  held[1].resolve({ status: 401 });
  await second;
  assert.deepEqual([page.wiped, page.replaced], [1, ["/login?next=%2Fpipelines%2Fflow"]]);
});

test("checkSession: no answer is not a lost session, and one question is in flight at a time", async () => {
  const held = hold();
  const a = checkSession();
  const b = checkSession();
  assert.equal(a, b);
  assert.equal(held.length, 1);
  held[0].reject(new Error("offline"));
  await a;
  assert.deepEqual([page.wiped, page.replaced], [0, []]);
  const c = checkSession();
  assert.equal(held.length, 2, "the next one asks again");
  held[1].resolve({ status: 500 });
  await c;
  assert.equal(page.wiped, 0, "a server error is not a 401");
});

test("checkSession on the sign-in page does nothing about a 401 (it would send the page to itself)", async () => {
  window.location.pathname = "/login";
  const held = hold();
  const asked = checkSession();
  held[0].resolve({ status: 401 });
  await asked;
  assert.deepEqual([page.wiped, page.replaced], [0, []]);
});

/** A page with an event stream and a visibility the test changes. */
function withStream() {
  const sources = [];
  globalThis.EventSource = class {
    static CLOSED = 2;
    constructor(url) {
      this.url = url;
      this.readyState = 1;
      this.handlers = {};
      sources.push(this);
    }
    addEventListener(type, fn) { this.handlers[type] = fn; }
    close() { this.readyState = 2; }
  };
  const handlers = new Set();
  globalThis.document = {
    visibilityState: "visible",
    addEventListener: (type, fn) => type === "visibilitychange" && handlers.add(fn),
    removeEventListener: (type, fn) => handlers.delete(fn),
  };
  return { sources, handlers, show: (state) => { document.visibilityState = state; [...handlers].forEach((fn) => fn()); } };
}

test("a stream that closed for good asks the session once however many callers listen, and still tells each caller", async () => {
  const held = hold();
  const stream = withStream();
  const { connectEvents } = await import(`${JS}tasks/events.js?closed=${Math.random()}`);
  const told = [];
  const stops = [connectEvents({ onEvent() {}, onOpen() {}, onClosed: () => told.push("a") }), connectEvents({ onEvent() {}, onOpen() {}, onClosed: () => told.push("b") })];
  stream.sources[0].readyState = 2;
  stream.sources[0].handlers.error();
  assert.deepEqual(told, ["a", "b"]);
  assert.equal(held.length, 1, "one question for two callers");
  held[0].resolve({ status: 401 });
  await flush();
  assert.equal(page.wiped, 1);
  stops.forEach((stop) => stop());
});

test("a stream that is only reconnecting asks nothing", async () => {
  hold();
  const stream = withStream();
  const { connectEvents } = await import(`${JS}tasks/events.js?reconnect=${Math.random()}`);
  const stop = connectEvents({ onEvent() {}, onOpen() {} });
  stream.sources[0].readyState = 0; // the browser connects again by itself
  stream.sources[0].handlers.error();
  assert.equal(questions.length, 0);
  stop();
});

test("a tab that becomes visible asks the session; one that becomes hidden does not; the last caller that goes stops listening", async () => {
  const held = hold();
  const stream = withStream();
  const { connectEvents } = await import(`${JS}tasks/events.js?visible=${Math.random()}`);
  const stop = connectEvents({ onEvent() {}, onOpen() {} });
  stream.show("hidden");
  assert.equal(questions.length, 0);
  stream.show("visible");
  assert.equal(questions.length, 1);
  held[0].resolve({ status: 401 });
  await flush();
  assert.equal(page.wiped, 1);
  stop();
  const count = questions.length;
  stream.show("visible");
  assert.equal(questions.length, count, "no caller is left to ask");
});
