import assert from "node:assert/strict";
import { test } from "node:test";
import { readDoc, listedModules } from "../../openartifact/static/js/components/help-doc-model.js";

const doc = {
  title: "Writing the code",
  sections: [
    { id: "a", heading: "What it sees", text: "`context` is the run." },
    { id: "b", heading: "Example", text: "", example: "result = {}" },
    { id: "c", heading: "Imports", text: "", groups: [{ id: "x", label: "Text", modules: ["re", "json"] }, { id: "y", label: "Empty", modules: [] }] },
    { id: "d", heading: "Nothing to show", text: "  " },
    { id: "e", heading: "", text: "no heading" },
  ],
};

test("a document keeps the sections that have a heading and something to show", () => {
  const read = readDoc(doc);
  assert.equal(read.title, "Writing the code");
  assert.deepEqual(read.sections.map((s) => s.id), ["a", "b", "c"]);
});

test("a group without modules is dropped and the modules are listed in the order given", () => {
  const read = readDoc(doc);
  assert.deepEqual(read.sections[2].groups.map((g) => g.id), ["x"]);
  assert.deepEqual(listedModules(read), ["re", "json"]);
});

test("garbage gives an empty document, never an exception", () => {
  for (const raw of [null, undefined, 5, "x", { sections: "no" }, { sections: [null, 3] }]) {
    assert.deepEqual(readDoc(raw).sections, []);
  }
});

test("an example is kept as written and a blank one is none", () => {
  const read = readDoc({ sections: [{ id: "e", heading: "E", example: "  \n", text: "t" }, { id: "f", heading: "F", example: "x = 1\n", text: "" }] });
  assert.equal(read.sections[0].example, null);
  assert.equal(read.sections[1].example, "x = 1\n");
});
