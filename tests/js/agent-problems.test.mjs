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

test("what a provider of a gateway lacks is said in the language of the page and names the provider (ADR-116, update of 2026-12-13)", () => {
  assert.equal(
    problemText("The provider openai-compatible needs the address of the model server: set the Model server (gateway)"),
    "The provider openai-compatible needs the address of the model server: set the Model server (gateway).",
  );
  assert.equal(
    problemText("The provider openai-compatible needs the name of the model at the gateway, such as ai-hub/model-name"),
    "The provider openai-compatible needs the name of the model at the gateway, such as ai-hub/model-name.",
  );
  for (const key of ["agents.problem.gateway_needed", "agents.problem.gateway_model_needed"]) {
    assert.match(de[key], /\{provider\}/, key);
    assert.doesNotMatch(de[key], /\b(needs the|set the)\b/, "not English");
  }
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
