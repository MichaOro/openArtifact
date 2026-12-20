/* Source scan (ADR-194 5.4, test T11): everything the page keeps in the browser goes through the registry of theme.js, so a key that no
 * one declared cannot be stored and a session key cannot land in localStorage. The scan reads the sources under static/js; the checks
 * themselves are tried on small samples first, so a scan that stopped seeing anything would fail here. */
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";

const ROOT = new URL("../../openartifact/static/js/", import.meta.url);

function sources(dir = ROOT, prefix = "") {
  const found = [];
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    if (entry.isDirectory()) found.push(...sources(new URL(`${entry.name}/`, dir), `${prefix}${entry.name}/`));
    else if (entry.name.endsWith(".js")) found.push({ file: `${prefix}${entry.name}`, text: readFileSync(new URL(entry.name, dir), "utf8") });
  }
  return found;
}

/** The code of a source without its comments (a mention in a comment is no access). */
const code = (text) => text.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|\s)\/\/.*$/gm, "$1");

/** The storage the page may reach, by the name of the object. A file on the list is the one place that does it, with its reason. */
const ALLOWED = {
  "theme.js": { storage: "the registry itself: the only code that touches localStorage and sessionStorage" },
  "i18n.js": { cookie: "the language preference `oa_lang` is a cookie of the pref class, not a storage key" },
};
const STORAGE_API = { storage: /\b(?:localStorage|sessionStorage|indexedDB)\b|\bcaches\s*\.|navigator\s*\.\s*serviceWorker|\bBroadcastChannel\b/, cookie: /\bdocument\s*\.\s*cookie\b/ };

function storageUses(text) {
  const source = code(text);
  return Object.entries(STORAGE_API).filter(([, pattern]) => pattern.test(source)).map(([kind]) => kind);
}

/** The literals that look like a key of this application: `oa-...`, `oa.xxx...`, `openartifact-...` (a template literal gives its fixed start). */
function keyLiterals(text) {
  const found = [];
  for (const match of code(text).matchAll(/(["'`])((?:oa[-.]|openartifact-)[A-Za-z0-9._-]*)(\$\{)?/g)) found.push({ literal: match[2], family: Boolean(match[3]) });
  return found;
}

const registry = (() => {
  const store = () => ({ length: 0, key: () => null, getItem: () => null, setItem() {}, removeItem() {} });
  const query = () => ({ matches: false, addEventListener() {} });
  const window = { localStorage: store(), sessionStorage: store(), location: { pathname: "/" }, matchMedia: query, addEventListener() {}, clearTimeout() {}, setTimeout: () => 0 };
  const root = { getAttribute: () => null, setAttribute() {}, classList: { add() {}, remove() {} } };
  const document = { documentElement: root, dispatchEvent() {}, addEventListener() {} };
  vm.runInNewContext(readFileSync(new URL("theme.js", ROOT), "utf8"), { window, document, CustomEvent: class {}, console });
  return window.OpenArtifact.storage;
})();

test("the scan sees what it is meant to see (samples)", () => {
  assert.deepEqual(storageUses("const a = localStorage.getItem('x');"), ["storage"]);
  assert.deepEqual(storageUses("window.sessionStorage.setItem(k, v)"), ["storage"]);
  assert.deepEqual(storageUses("indexedDB.open('x')"), ["storage"]);
  assert.deepEqual(storageUses("await caches.open('x')"), ["storage"]);
  assert.deepEqual(storageUses("navigator.serviceWorker.register('/sw.js')"), ["storage"]);
  assert.deepEqual(storageUses("document.cookie = 'a=b'"), ["cookie"]);
  assert.deepEqual(storageUses("// localStorage in a comment\n/* sessionStorage here too */ const x = 1; // and indexedDB"), []);
  assert.deepEqual(keyLiterals('const k = "oa-secret-thing"; x(`oa-family-${id}`); y("openartifact-x"); z("other")'), [
    { literal: "oa-secret-thing", family: false },
    { literal: "oa-family-", family: true },
    { literal: "openartifact-x", family: false },
  ]);
  assert.equal(registry.kindOf("oa-secret-thing"), null);
  assert.ok(sources().length > 100, "the sources were found");
});

test("only theme.js touches localStorage, sessionStorage, IndexedDB, the Cache API or a service worker; only i18n.js writes a cookie", () => {
  const offenders = [];
  for (const { file, text } of sources()) {
    for (const kind of storageUses(text)) if (!ALLOWED[file]?.[kind]) offenders.push(`${file} (${kind})`);
  }
  assert.deepEqual(offenders, [], "every access goes through the registry: window.OpenArtifact.storage or storage.js");
});

test("every key literal under static/js is registered, and no key is registered twice", () => {
  const unregistered = [];
  for (const { file, text } of sources()) {
    for (const { literal, family } of keyLiterals(text)) {
      // a family is given by its start (`oa-management-${name}`): a name with one more character must be registered
      const declaredPrefix = registry.entries.some((entry) => entry.prefix === literal); // the registry names a family by its start
      if (!declaredPrefix && !registry.kindOf(family ? `${literal}x` : literal)) unregistered.push(`${file}: ${literal}${family ? "${...}" : ""}`);
    }
  }
  assert.deepEqual(unregistered, []);
  const names = registry.entries.map((entry) => entry.key ?? entry.prefix);
  assert.equal(new Set(names).size, names.length, "one class per key");
  for (const entry of registry.entries) assert.ok(["pref", "session"].includes(entry.kind), entry.key ?? entry.prefix);
});

test("what a person made or named is a session key: the clipboard, board groups, last pipeline and the dry-run card", () => {
  for (const key of ["oa-node-clipboard", "oa-board-groups", "oa-last-pipeline", "oa-dry-run-card-any"]) assert.equal(registry.kindOf(key), "session", key);
});

test("no script reads or writes a token or the session cookie, and no request sets an Authorization header", () => {
  const offenders = sources().filter(({ text }) => /\bAuthorization\b|\boa_session\b/.test(code(text))).map(({ file }) => file);
  assert.deepEqual(offenders, []);
});

test("fetch is called directly only by http.js (its 401 path), wipe.js (the session check, which is that path) and i18n.js (a public static file)", () => {
  const allowed = new Set(["http.js", "wipe.js", "i18n.js"]);
  const offenders = sources().filter(({ file, text }) => !allowed.has(file) && /(?<![.\w])fetch\s*\(/.test(code(text))).map(({ file }) => file);
  assert.deepEqual(offenders, [], "use request, requestList or fetchChecked of http.js");
});
