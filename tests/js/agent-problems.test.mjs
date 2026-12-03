/* The problems of an agent the server words in English (agents/render.py `unused_inputs`): the known ones are shown in the language of the page. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { problemText } from "../../openartifact/static/js/agents/model.js";

const de = JSON.parse(readFileSync(new URL("../../openartifact/i18n/locales/de.json", import.meta.url), "utf8"));

test("the warning about an artifact input no prompt uses is translated and says what to do", () => {
  const shown = problemText("Input title comes from the artifact but no prompt uses it: the agent does not receive it");
  assert.equal(shown, "Input title comes from the artifact, but no prompt uses it: the agent does not receive it. Use ${input.title} in a prompt.");
});

test("the warning about a mapped input no prompt uses is translated", () => {
  assert.match(problemText("Input epic is mapped but no prompt uses it: the agent does not receive it"), /^Input epic is mapped, but no prompt uses it.*\$\{input\.epic\}/);
});

test("any other problem is shown as the server wrote it", () => {
  assert.equal(problemText("The user prompt is empty"), "The user prompt is empty");
});

test("the German texts of the warnings exist and keep the name and the reference", () => {
  for (const key of ["agents.problem.input_artifact_unused", "agents.problem.input_mapped_unused"]) {
    assert.match(de[key], /\{name\}/, key);
    assert.match(de[key], /\{reference\}/, key);
    assert.doesNotMatch(de[key], /\b(comes from|no prompt uses)\b/, "not English");
  }
});
