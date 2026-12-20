/* The registry of stored keys and what wipes it (ADR-194 5.4, tests T11 to T13 and T14 for one tab): theme.js is run in a context with
 * stand-ins for the window, the two storages and fetch; nothing waits, every answer of the server is one the test hands over. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";

const JS = "../../openartifact/static/js/";
const THEME = readFileSync(new URL(`${JS}theme.js`, import.meta.url), "utf8");

/** A Web Storage stand-in (length, key, getItem, setItem, removeItem). */
function memory(initial = {}) {
  const data = new Map(Object.entries(initial));
  return {
    data,
    get length() { return data.size; },
    key: (i) => [...data.keys()][i] ?? null,
    getItem: (k) => data.get(k) ?? null,
    setItem: (k, v) => void data.set(k, String(v)),
    removeItem: (k) => void data.delete(k),
  };
}

/** Runs theme.js as the browser would at the top of <head>. `fetch` answers `/api/session`; `calls` lists what the page did. */
function load({ pathname = "/pipelines", local = {}, session = {}, fetchAnswer = null } = {}) {
  const calls = { fetch: [], replace: [], reload: 0, channels: 0, console: [] };
  const listeners = { window: {}, document: {} };
  const root = { hidden: false, attrs: {}, getAttribute(k) { return this.attrs[k] ?? null; }, setAttribute(k, v) { this.attrs[k] = v; }, classList: { add() {}, remove() {} } };
  const localStorage = memory(local);
  const sessionStorage = memory(session);
  const query = () => ({ matches: false, addEventListener() {} });
  const window = {
    localStorage,
    sessionStorage,
    location: { pathname, replace: (url) => calls.replace.push(url), reload: () => (calls.reload += 1) },
    matchMedia: query,
    addEventListener: (type, fn) => (listeners.window[type] ??= []).push(fn),
    clearTimeout() {},
    setTimeout: () => 0,
    fetch: (...args) => {
      calls.fetch.push(args);
      return fetchAnswer(...args);
    },
  };
  const document = {
    documentElement: root,
    dispatchEvent() {},
    addEventListener: (type, fn) => (listeners.document[type] ??= []).push(fn),
  };
  const sandbox = {
    window,
    document,
    console: { error: (...a) => calls.console.push(a.join(" ")) },
    CustomEvent: class { constructor(type, init) { this.type = type; this.detail = init?.detail; } },
    encodeURIComponent,
    BroadcastChannel: class { constructor() { calls.channels += 1; } postMessage() { calls.channels += 1; } },
  };
  vm.runInNewContext(THEME, sandbox);
  const fire = (target, type, event) => (listeners[target][type] ?? []).forEach((fn) => fn(event));
  return { oa: window.OpenArtifact, window, root, localStorage, sessionStorage, calls, fire };
}

const SESSION_KEYS = ["oa-node-clipboard", "oa-last-pipeline", "oa-board-groups", "oa-nav-section", "oa.assistant.open", "oa.assistant.dock", "oa.assistant.pos", "oa.assistant.session", "oa-dry-run-card-g1"];
const PREF_KEYS = ["openartifact-theme", "openartifact-sidebar", "openartifact-card-nav", "openartifact-answer-rail", "oa-management-actions"];

test("every key has a class: the clipboard, board groups, last pipeline, dry-run card and assistant state are session, the view options pref", () => {
  const { oa } = load();
  for (const key of SESSION_KEYS) assert.equal(oa.storage.kindOf(key), "session", key);
  for (const key of PREF_KEYS) assert.equal(oa.storage.kindOf(key), "pref", key);
  assert.equal(oa.storage.kindOf("oa-something-new"), null);
  assert.equal(oa.storage.kindOf("oa-management-"), null, "a prefix alone is no key");
  assert.equal(oa.storage.kindOf(null), null);
});

test("a key goes to the storage of its class, whichever call writes it, and never to the other one", () => {
  const { oa, localStorage, sessionStorage } = load();
  for (const key of SESSION_KEYS) oa.storage.write(key, "v");
  for (const key of PREF_KEYS) oa.storage.write(key, "v");
  assert.deepEqual([...sessionStorage.data.keys()].sort(), [...SESSION_KEYS].sort());
  assert.deepEqual([...localStorage.data.keys()].sort(), [...PREF_KEYS].sort());
  assert.equal(oa.storage.read("oa-node-clipboard"), "v");
  oa.storage.remove("oa-node-clipboard");
  assert.equal(sessionStorage.data.has("oa-node-clipboard"), false);
});

test("the area of one class refuses the keys of the other, and the keys that are not registered", () => {
  const { oa, localStorage, sessionStorage, calls } = load({ local: { "oa-node-clipboard": "old copy" } });
  oa.storage.session.setItem("openartifact-theme", "dark");
  oa.storage.pref.setItem("oa-node-clipboard", "x");
  oa.storage.session.setItem("oa-nobody-knows", "x");
  assert.equal(sessionStorage.data.size, 0);
  assert.equal(localStorage.data.get("openartifact-theme"), undefined);
  assert.equal(localStorage.data.get("oa-node-clipboard"), "old copy", "an earlier version's copy in localStorage is not read as a session key");
  assert.equal(oa.storage.session.getItem("oa-node-clipboard"), null);
  assert.equal(calls.console.length, 3, "each refusal is reported");
});

test("a wipe removes every session key and no preference, and refuses later session writes (the tombstone)", () => {
  const { oa, localStorage, sessionStorage } = load();
  for (const key of SESSION_KEYS) oa.storage.write(key, "secret title");
  for (const key of PREF_KEYS) oa.storage.write(key, "keep");
  sessionStorage.setItem("not-ours", "another script's key"); // not in the registry: a wipe by registry leaves what is not ours
  oa.storage.wipe();
  assert.deepEqual([...sessionStorage.data.keys()], ["not-ours"]);
  assert.equal(localStorage.data.size, PREF_KEYS.length);
  oa.storage.write("oa-node-clipboard", "late write");
  oa.storage.session.setItem("oa-board-groups", "late write");
  assert.equal(sessionStorage.data.has("oa-node-clipboard"), false);
  assert.equal(sessionStorage.data.has("oa-board-groups"), false);
  oa.storage.write("openartifact-theme", "dark");
  assert.equal(localStorage.data.get("openartifact-theme"), "dark", "a preference can still be saved");
});

test("a storage that is missing or throws reads as nothing and writes nothing, without an error", () => {
  const { oa, window } = load();
  const broken = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); }, removeItem() { throw new Error("blocked"); } };
  Object.defineProperty(window, "sessionStorage", { get() { throw new Error("denied"); } });
  assert.equal(oa.storage.read("oa-board-groups"), null);
  oa.storage.write("oa-board-groups", "x");
  oa.storage.remove("oa-board-groups");
  oa.storage.wipe();
  Object.defineProperty(window, "localStorage", { value: broken });
  assert.equal(oa.storage.read("openartifact-theme"), null);
  oa.storage.write("openartifact-theme", "dark");
});

test("the login page removes every session key and leaves the preferences; another page keeps its keys", () => {
  const stored = { "oa-node-clipboard": "x", "oa-board-groups": "y" };
  const login = load({ pathname: "/login", session: stored, local: { "openartifact-theme": "dark" } });
  assert.equal(login.sessionStorage.data.size, 0);
  assert.equal(login.localStorage.data.get("openartifact-theme"), "dark");
  assert.equal(login.calls.channels, 0, "the login page tells no other tab (it would sign them all out)");
  assert.equal(load({ pathname: "/pipelines", session: stored }).sessionStorage.data.size, 2);
});

test("the logout form wipes before it leaves; another form does not", () => {
  const page = load({ session: { "oa-node-clipboard": "x" } });
  const form = (action) => ({ target: { getAttribute: () => action } });
  page.fire("document", "submit", form("/login"));
  assert.equal(page.sessionStorage.data.size, 1);
  page.fire("document", "submit", form("/logout"));
  assert.equal(page.sessionStorage.data.size, 0);
  assert.equal(page.calls.channels, 0);
});

/** A page restored from the back/forward cache; the test answers the question it asks (`pending`). */
function restored(state = {}) {
  const pending = [];
  const page = load({ session: { "oa-last-pipeline": '{"slug":"x"}' }, ...state, fetchAnswer: () => new Promise((resolve, reject) => pending.push({ resolve, reject })) });
  page.fire("window", "pageshow", { persisted: true });
  return { page, pending };
}
const flush = () => new Promise((resolve) => setImmediate(resolve));

test("pageshow of a restored page hides the document at once, before the server has answered; 204 shows it again", async () => {
  const { page, pending } = restored();
  assert.equal(page.root.hidden, true, "hidden synchronously, while the question is still on its way");
  assert.equal(pending.length, 1);
  assert.equal(JSON.stringify(page.calls.fetch[0]), JSON.stringify(["/api/session", { cache: "no-store", credentials: "same-origin" }]), "never from the HTTP cache, and no renewal: a plain GET");
  pending[0].resolve({ status: 204 });
  await flush();
  assert.equal(page.root.hidden, false);
  assert.equal(page.calls.replace.length, 0);
});

test("pageshow without persisted (a normal load) asks nothing and hides nothing", () => {
  const page = load({ fetchAnswer: () => assert.fail("no question") });
  page.fire("window", "pageshow", { persisted: false });
  assert.equal(page.root.hidden, false);
  assert.equal(page.calls.fetch.length, 0);
});

test("pageshow on the login page asks nothing (it would send the login page to itself)", () => {
  const page = load({ pathname: "/login", fetchAnswer: () => assert.fail("no question") });
  page.fire("window", "pageshow", { persisted: true });
  assert.equal(page.root.hidden, false);
});

test("pageshow with a 401 wipes the session keys and goes to the sign-in, the document stays hidden", async () => {
  const { page, pending } = restored();
  pending[0].resolve({ status: 401 });
  await flush();
  assert.equal(page.sessionStorage.data.size, 0);
  assert.deepEqual(page.calls.replace, ["/login?next=%2Fpipelines"]);
  assert.equal(page.root.hidden, true);
});

test("pageshow with no answer stays hidden, asks once more, then loads the page again; no answer is never a reveal", async () => {
  const { page, pending } = restored();
  pending[0].reject(new Error("offline"));
  await flush();
  assert.equal(pending.length, 2, "one more try");
  assert.equal(page.root.hidden, true);
  assert.equal(page.calls.reload, 0);
  pending[1].resolve({ status: 502 }); // an answer that is neither 204 nor 401 is no permission to show
  await flush();
  assert.equal(page.root.hidden, true);
  assert.equal(page.calls.reload, 1);
  assert.equal(pending.length, 2);
  assert.equal(page.sessionStorage.data.size, 1, "an unclear answer wipes nothing");
});
