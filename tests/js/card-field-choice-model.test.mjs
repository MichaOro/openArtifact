/* Where a setting takes its text from (static/js/components/card-field-choice-model.js): the stored string stays compatible with what exists. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { CARD, FIXED, NONE, RUN, fieldChoices, inputChoices, inputPointerTo, pointerTo, readSource, runInputsOf, writeSource } from "../../openartifact/static/js/components/card-field-choice-model.js";

test("an empty value is none, exactly one card reference is a card field, anything else is a fixed text", () => {
  assert.deepEqual(readSource(""), { mode: NONE, field: "" });
  assert.deepEqual(readSource(null), { mode: NONE, field: "" });
  assert.deepEqual(readSource("  \${card.repository} "), { mode: CARD, field: "repository" });
  assert.deepEqual(readSource("https://github.com/acme/site"), { mode: FIXED, field: "" });
  // a manual reference with more around it keeps working and is shown as typed
  assert.deepEqual(readSource("https://github.com/\${card.owner}/site"), { mode: FIXED, field: "" });
  assert.deepEqual(readSource("\${card.repository}/x"), { mode: FIXED, field: "" });
  assert.deepEqual(readSource("\${input.repo}/x"), { mode: FIXED, field: "" });
  assert.deepEqual(readSource("\${input.Bad-Name}"), { mode: FIXED, field: "" });
  assert.deepEqual(readSource("\${card.Bad-Name}"), { mode: FIXED, field: "" });
});

test("exactly one input reference is a value of the run, written back as the reference the engine resolves", () => {
  assert.deepEqual(readSource(" \${input.repo} "), { mode: RUN, field: "repo" });
  assert.equal(writeSource({ mode: RUN, field: "repo" }), "\${input.repo}");
  assert.equal(writeSource({ mode: RUN }), "", "no input chosen yet: nothing is stored");
  assert.equal(inputPointerTo("repo"), "\${input.repo}");
  assert.deepEqual(readSource(writeSource({ mode: RUN, field: "last_repo" })), { mode: RUN, field: "last_repo" });
});

test("the list of the run's inputs offers the declared ones, skips unnamed rows and keeps a stored one that is not declared, marked", () => {
  const inputs = [{ name: "repo" }, { name: "" }, { name: "note" }];
  assert.deepEqual(inputChoices(inputs, "repo").map((c) => [c.value, c.missing]), [["repo", false], ["note", false]]);
  assert.deepEqual(inputChoices(inputs, "gone").at(-1), { value: "gone", label: "gone", missing: true });
  assert.equal(inputChoices(undefined, "").length, 0);
});

test("a choice writes the value that is stored", () => {
  assert.equal(writeSource({ mode: NONE, text: "ignored" }), "");
  assert.equal(writeSource({ mode: FIXED, text: " https://github.com/acme/site " }), "https://github.com/acme/site");
  assert.equal(writeSource({ mode: CARD, field: "mco" }), "\${card.mco}");
  assert.equal(writeSource({ mode: CARD }), "", "no field chosen yet: nothing is stored");
  assert.equal(pointerTo("repository"), "\${card.repository}");
});

test("what is written reads back as the same choice", () => {
  for (const choice of [{ mode: CARD, field: "repository" }, { mode: FIXED, text: "main" }, { mode: NONE }]) {
    const back = readSource(writeSource(choice));
    assert.equal(back.mode, choice.mode);
    assert.equal(back.field, choice.field ?? "");
  }
});

test("the list offers the artifact's fields and keeps a stored one the artifact lost, marked", () => {
  const fields = [{ name: "repository", label: "Repository" }, { name: "branch", label: "branch" }];
  assert.deepEqual(fieldChoices(fields, "repository").map((c) => [c.value, c.label, c.missing]), [["repository", "Repository (repository)", false], ["branch", "branch", false]]);
  const lost = fieldChoices(fields, "mco");
  assert.deepEqual(lost.at(-1), { value: "mco", label: "mco", missing: true });
  assert.equal(fieldChoices(undefined, "").length, 0);
});

test("the inputs of the run are the declared ones without those that come from the artifact", () => {
  const declared = [{ name: "work_branch", source: "mapped" }, { name: "page", source: "artifact" }, { name: "note" }];
  assert.deepEqual(runInputsOf(declared).map((i) => i.name), ["work_branch", "note"]);
  assert.deepEqual(runInputsOf(undefined), []);
  // one the agent does not declare (any more) stays in the list, marked, so it is not lost silently
  assert.deepEqual(inputChoices(runInputsOf(declared), "gone").at(-1), { value: "gone", label: "gone", missing: true });
});
