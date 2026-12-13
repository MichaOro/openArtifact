/* The length of a content text in the browser (ADR-178 addendum 4): the one source of the length (limits.js, the page's block `size-limits`) and
 * the rules of the line under a content field (components/content-length-model.js). */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { CONTENT_CHARS_STANDARD, contentChars, forgetLimits, limitsOf } from "../../openartifact/static/js/limits.js";
import { SHOWN_FROM, charactersOf, contentSetting, isShown, lengthLine, lengthProblem, measure, tooLongSentence } from "../../openartifact/static/js/components/content-length-model.js";

const JS = new URL("../../openartifact/static/js/", import.meta.url);

/** A page whose block says `text` (what i18n/web.py renders), for the time of `body`. */
function onPage(text, body) {
  globalThis.document = { getElementById: (id) => (id === "size-limits" && text !== null ? { textContent: text } : null) };
  forgetLimits();
  try {
    return body();
  } finally {
    delete globalThis.document;
    forgetLimits();
  }
}

test("the length comes from the page's block, read once, and is never less than the standard", () => {
  assert.equal(CONTENT_CHARS_STANDARD, 100_000);
  assert.equal(contentChars(), 100_000, "no page (a unit test): the standard");
  assert.equal(onPage('{"content_max_chars": 150000}', () => contentChars()), 150_000);
  assert.equal(onPage(null, () => contentChars()), 100_000, "a page without the block");
  for (const broken of ["", "{", '{"content_max_chars": 99999}', '{"content_max_chars": "150000"}', '{"content_max_chars": 150000.5}', "null"]) {
    assert.equal(limitsOf(broken).content_max_chars, 100_000, broken);
  }
  onPage('{"content_max_chars": 150000}', () => {
    assert.equal(contentChars(), 150_000);
    globalThis.document = { getElementById: () => ({ textContent: '{"content_max_chars": 200000}' }) };
    assert.equal(contentChars(), 150_000, "read once: the length of a page changes with a new page");
  });
});

test("every place of the browser that held 100,000 reads the one source", () => {
  const places = [
    "editor/setting-controls.js", "editor/mapping-targets-model.js", "components/field-rows.js", "tasks/field-rail.js",
    "components/schema-fields-model.js", "components/markdown.js", "artifact-fields/fields-editor.js", "components/content-length-model.js",
  ];
  for (const place of places) {
    const source = readFileSync(new URL(place, JS), "utf8");
    assert.match(source, /import \{[^}]*contentChars[^}]*\} from "\.\.\/limits\.js"/, place);
    assert.doesNotMatch(source, /100_?000/, `${place} names no length of its own`);
  }
});

test("a text is counted as the server counts it: a character outside the BMP is one", () => {
  assert.equal(charactersOf(""), 0);
  assert.equal(charactersOf("abc"), 3);
  assert.equal(charactersOf("a😀b"), 3, "a surrogate pair is one character, as Python's len");
  assert.equal(charactersOf("\ud83d"), 1, "a lone half is a character of its own");
  assert.equal(charactersOf(null), 0);
});

test("the line says the count against the length, and the sentence with the setting when the text is longer", () => {
  assert.deepEqual(measure("x".repeat(150_000), 150_000), { length: 150_000, most: 150_000, over: false });
  assert.deepEqual(measure("x".repeat(150_001), 150_000), { length: 150_001, most: 150_000, over: true });
  assert.deepEqual(measure("x".repeat(100_001)), { length: 100_001, most: 100_000, over: true }, "the page's length by default");
  assert.equal(lengthLine({ length: 12_345, most: 150_000, over: false }), "12,345 / 150,000 characters");
  const sentence = "The text has 150,001 characters, at most 150,000 are taken (the content length, Settings > Personal > Execution, Content length). Nothing was cut.";
  assert.equal(lengthLine({ length: 150_001, most: 150_000, over: true }), sentence);
  assert.equal(tooLongSentence(150_001, 150_000), sentence);
  assert.equal(contentSetting(), "the content length, Settings > Personal > Execution, Content length", "as the server's sentence names it (limits.CONTENT_SETTING)");
  assert.equal(lengthProblem("x".repeat(150_000), 150_000), null);
  assert.equal(lengthProblem("x".repeat(150_001), 150_000), sentence);
});

test("the line is shown from nine tenths of the length on and always when the text is longer; a short text has none", () => {
  assert.equal(SHOWN_FROM, 0.9);
  assert.equal(isShown(measure("", 150_000)), false);
  assert.equal(isShown(measure("x".repeat(134_999), 150_000)), false);
  assert.equal(isShown(measure("x".repeat(135_000), 150_000)), true);
  assert.equal(isShown(measure("x".repeat(150_001), 150_000)), true);
  assert.equal(isShown({ length: 160_000, most: 150_000, over: true }), true);
});

test("the content fields carry no maxlength: the counter refuses, the field never cuts a paste", () => {
  const templates = new URL("../../openartifact/templates/", import.meta.url);
  const sources = {
    "components/create_task_modal.html": 1,
    "components/comments_panel.html": 1,
    "regions/agent_editor/prompts_panel.html": 2,
  };
  for (const [file, count] of Object.entries(sources)) {
    const source = readFileSync(new URL(file, templates), "utf8");
    assert.doesNotMatch(source, /max_length\b|maxlength="\{\{ (body|comment|prompt)_max_length/, file);
    assert.equal((source.match(/data-content-text|"content": True/g) ?? []).length, count, file);
  }
});
