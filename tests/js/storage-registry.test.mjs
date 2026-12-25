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
function load({ pathname = "/pipelines", local = {}, session = {}, fetchAnswer = null, binding = null } = {}) {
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
    // the page binding of a signed-in page (ADR-194): <meta name="oa-binding" content="...">
    querySelector: (selector) => (selector === 'meta[name="oa-binding"]' && binding !== null ? { getAttribute: (name) => (name === "content" ? binding : null) } : null),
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
  assert.equal(localStorage.data.has("oa-node-clipboard"), false, "an earlier version's copy in localStorage is removed at load, never read as a session key");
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

test("a restored page sends its binding to the server; 204 shows it, and nothing else of the page leaves", async () => {
  const { page, pending } = restored({ binding: "pad.masked" });
  assert.equal(page.calls.fetch[0][1].headers["X-OA-Binding"], "pad.masked");
  pending[0].resolve({ status: 204 });
  await flush();
  assert.equal(page.root.hidden, false);
});

test("a 409 is a change of identity: the session keys are wiped, the page is loaded again and stays hidden meanwhile", async () => {
  const { page, pending } = restored({ binding: "pad.masked" });
  pending[0].resolve({ status: 409 });
  await flush();
  assert.equal(page.sessionStorage.data.size, 0);
  assert.equal(page.calls.reload, 1);
  assert.equal(page.calls.replace.length, 0, "no sign-in: the person is signed in, the server answers for them");
  assert.equal(page.root.hidden, true);
  assert.equal(pending.length, 1, "no second question");
});

test("a page without a binding (open mode) asks as before: no header, 409 never expected", () => {
  const { page } = restored();
  assert.equal("headers" in page.calls.fetch[0][1], false);
});

const OLD_LOCAL = { "oa-node-clipboard": "copied nodes", "oa-last-pipeline": '{"slug":"x"}', "oa-board-groups": '["Secret group"]', "oa-dry-run-card-1": "7", "oa-dry-run-card-abc": "8" };

test("the first load after the upgrade removes the old localStorage copies of the keys that moved to the session class, on any page, and keeps the preferences", () => {
  const prefs = { "openartifact-theme": "dark", "openartifact-sidebar": "collapsed", "oa-management-actions": "grid" };
  for (const pathname of ["/pipelines", "/login"]) {
    const page = load({ pathname, local: { ...OLD_LOCAL, ...prefs } });
    assert.deepEqual(Object.fromEntries(page.localStorage.data), prefs, pathname);
  }
  assert.equal(load({ local: OLD_LOCAL }).oa.storage.read("oa-node-clipboard"), null);
});

test("a wipe also removes session keys that are in localStorage (a copy that came back), and keeps the preferences with their values", () => {
  const page = load({ local: { "openartifact-theme": "dark" }, session: { "oa-node-clipboard": "x" } });
  page.localStorage.setItem("oa-board-groups", "late copy"); // after the load, as an old tab of the earlier version would write it
  page.oa.storage.wipe();
  assert.deepEqual(Object.fromEntries(page.localStorage.data), { "openartifact-theme": "dark" });
  assert.equal(page.sessionStorage.data.size, 0);
});

test("a wipe removes every key of the own name space that is not a preference, and no key outside it (ADR-194 5.4: only preferences survive)", () => {
  const own = { "oa-unreg": "1", "oa.unreg": "2", "openartifact-unreg": "3" };
  const page = load({ local: { ...own, "other-app": "x", "openartifact-theme": "dark" }, session: { ...own, "other-app": "y" } });
  page.oa.storage.wipe();
  assert.deepEqual([...page.localStorage.data.keys()].sort(), ["openartifact-theme", "other-app"]);
  assert.deepEqual([...page.sessionStorage.data.keys()], ["other-app"]);
});

test("the logout form is found by the path of its action or of the submit button's formaction, not by the exact text", () => {
  const wipes = (action, formaction) => {
    const page = load({ session: { "oa-node-clipboard": "x" } });
    const submitter = formaction === undefined ? null : { getAttribute: (name) => (name === "formaction" ? formaction : null) };
    page.fire("document", "submit", { target: { getAttribute: () => action }, submitter });
    return page.sessionStorage.data.size === 0;
  };
  assert.equal(wipes("/logout?x=1"), true);
  assert.equal(wipes("/logout#top"), true);
  assert.equal(wipes("/login", "/logout"), true, "a button with formaction wins over the form");
  assert.equal(wipes("/logout", "/login"), false, "a button that goes elsewhere does not sign out");
  assert.equal(wipes("/logout-not"), false);
  assert.equal(wipes("/login"), false);
});
