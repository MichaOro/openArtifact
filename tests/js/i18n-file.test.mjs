/* The browser side of the dictionary file (ADR-190): the module waits for the file, so t() is synchronous for every caller and no
 * key is shown; a failed first try is asked again; the language and the languages come from the page's data block. */
import assert from "node:assert/strict";
import { test } from "node:test";

const module = "../../openartifact/static/js/i18n.js";
let counter = 0;

/** Evaluate a fresh copy of i18n.js in a "page" whose `#i18n` block is `meta` and whose fetch is `answer`. */
async function inPage(meta, answer) {
  const calls = [];
  globalThis.document = { getElementById: (id) => (id === "i18n" ? { textContent: JSON.stringify(meta) } : null) };
  globalThis.fetch = async (url, options) => {
    calls.push({ url, options });
    return answer(calls.length);
  };
  try {
    return { i18n: await import(`${module}?page=${counter++}`), calls };
  } finally {
    delete globalThis.document;
    delete globalThis.fetch;
  }
}

const reply = (body, ok = true) => ({ ok, json: async () => body });
const meta = { lang: "de", languages: [{ code: "en", name: "English" }, { code: "de", name: "Deutsch" }], src: "/static/v0123456789ab/i18n/de.json" };

test("the module is ready only after the file arrived: t is synchronous and finds the texts at once", async () => {
  const { i18n, calls } = await inPage(meta, () => reply({ "common.save": "Speichern", "n.files.other": "{count} Dateien" }));
  assert.equal(i18n.t("common.save"), "Speichern");
  assert.equal(i18n.plural("n.files", 3), "3 Dateien");
  assert.equal(i18n.language(), "de");
  assert.deepEqual(i18n.languages().map((l) => l.code), ["en", "de"]);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, meta.src);
  assert.equal(calls[0].options.credentials, "same-origin"); // what the preload (crossorigin="anonymous") matches
});

test("a failed first try is asked again past the HTTP cache, and the second answer is used", async () => {
  const { i18n, calls } = await inPage(meta, (n) => (n === 1 ? reply({}, false) : reply({ "common.save": "Speichern" })));
  assert.equal(i18n.t("common.save"), "Speichern");
  assert.deepEqual(calls.map((c) => c.options.cache), ["default", "reload"]);
});

test("a file that cannot be had leaves keys as they are, never an error", async () => {
  const { i18n } = await inPage(meta, () => {
    throw new Error("offline");
  });
  assert.equal(i18n.t("common.save"), "common.save");
  assert.equal(i18n.language(), "de");
});
