/* The browser side of the dictionary script (ADR-190): the page's head runs the script before any module, so i18n.js reads what it
 * set, synchronously; the language and the languages come from the page's data block; a script that did not load leaves the keys
 * and one console error that names the file. */
import assert from "node:assert/strict";
import { test } from "node:test";

const module = "../../openartifact/static/js/i18n.js";
const PROPERTY = "__openartifactDictionary";
let counter = 0;

/** Evaluate a fresh copy of i18n.js in a "page" whose `#i18n` block is `meta` and whose dictionary script set `dictionary` (none: it did not load). */
async function inPage(meta, dictionary) {
  const errors = [];
  const original = console.error;
  console.error = (...args) => errors.push(args.join(" "));
  globalThis.document = { getElementById: (id) => (id === "i18n" ? { textContent: JSON.stringify(meta) } : null) };
  if (dictionary !== undefined) globalThis[PROPERTY] = dictionary;
  try {
    return { i18n: await import(`${module}?page=${counter++}`), errors };
  } finally {
    console.error = original;
    delete globalThis.document;
    delete globalThis[PROPERTY];
  }
}

const meta = { lang: "de", languages: [{ code: "en", name: "English" }, { code: "de", name: "Deutsch" }], src: "/static/v0123456789ab/i18n/de.js" };

test("the module reads the texts the script set: t is synchronous and finds them at once", async () => {
  const { i18n, errors } = await inPage(meta, { "common.save": "Speichern", "n.files.other": "{count} Dateien" });
  assert.equal(i18n.t("common.save"), "Speichern");
  assert.equal(i18n.plural("n.files", 3), "3 Dateien");
  assert.equal(i18n.language(), "de");
  assert.deepEqual(i18n.languages().map((l) => l.code), ["en", "de"]);
  assert.deepEqual(errors, []);
});

test("a script that did not load leaves the keys as they are and logs one error that names the file", async () => {
  const { i18n, errors } = await inPage(meta, undefined);
  assert.equal(i18n.t("common.save"), "common.save");
  assert.equal(i18n.language(), "de");
  assert.deepEqual(i18n.languages().map((l) => l.code), ["en", "de"]);
  assert.equal(errors.length, 1);
  assert.match(errors[0], /^i18n\.js: .*\/static\/v0123456789ab\/i18n\/de\.js/);
});

test("under Node the module is ready at once, English from the source file, and says nothing", async () => {
  const errors = [];
  const original = console.error;
  console.error = (...args) => errors.push(args.join(" "));
  try {
    const i18n = await import(`${module}?node=${counter++}`);
    assert.equal(i18n.t("common.save"), "Save");
    assert.equal(i18n.language(), "en");
  } finally {
    console.error = original;
  }
  assert.deepEqual(errors, []);
});
