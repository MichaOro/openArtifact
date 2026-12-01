/* The pure parts of the Workbench view (static/js/tasks/workbench-model.js, card #241): the tree of one execution's files, sizes in words. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { downloadUrl, findFile, isExpanded, rowsOf, sizeText, summaryOf, totalsOf, treeOf } from "../../openartifact/static/js/tasks/workbench-model.js";

const file = (path, id = path) => ({ id, path, size: 1 });

test("the files of an execution are a tree: folders first, then files, each by name with numbers counted as numbers", () => {
  const tree = treeOf([file("b.txt"), file("notes/a-10.md"), file("notes/a-2.md"), file("A.txt"), file("notes/deep/x.json"), file("Zeta/last.txt")]);
  assert.deepEqual(tree.map((e) => [e.kind, e.name]), [["folder", "notes"], ["folder", "Zeta"], ["file", "A.txt"], ["file", "b.txt"]]);
  const notes = tree[0];
  assert.equal(notes.path, "notes");
  assert.deepEqual(notes.children.map((e) => [e.kind, e.name]), [["folder", "deep"], ["file", "a-2.md"], ["file", "a-10.md"]]);
  assert.equal(notes.children[0].children[0].file.path, "notes/deep/x.json");
  assert.equal(notes.children[0].path, "notes/deep");
});

test("a file keeps the whole record of the server, so a click can open it by its id", () => {
  const record = { id: "f1", path: "a/b.txt", size: 5, format: "txt" };
  const [folder] = treeOf([record]);
  assert.deepEqual(folder.children[0].file, record);
});

test("a size is said in bytes below 1 KiB, in KiB below 1 MiB and in MiB above", () => {
  assert.equal(sizeText(0), "0 B");
  assert.equal(sizeText(1023), "1023 B");
  assert.equal(sizeText(1024), "1.0 KiB");
  assert.equal(sizeText(1536), "1.5 KiB");
  assert.equal(sizeText(1024 * 1024), "1.0 MiB");
  assert.equal(sizeText(5 * 1024 * 1024 + 524288), "5.5 MiB");
});

test("a file is found by its id in any execution, and a missing one is null", () => {
  const data = { executions: [{ files: [file("a", "1")] }, { files: [file("b", "2"), file("c", "3")] }] };
  assert.equal(findFile(data, "3").path, "c");
  assert.equal(findFile(data, "9"), null);
  assert.equal(findFile(null, "1"), null);
});

test("the rows of a table follow the tree: a folder row, then its entries one level deeper", () => {
  const rows = rowsOf([file("b.txt"), file("notes/a.md"), file("notes/deep/x.json")]);
  assert.deepEqual(rows.map((r) => [r.kind, r.name, r.depth]), [
    ["folder", "notes", 0],
    ["folder", "deep", 1],
    ["file", "x.json", 2],
    ["file", "a.md", 1],
    ["file", "b.txt", 0],
  ]);
  assert.equal(rows[2].file.path, "notes/deep/x.json");
  assert.deepEqual(rowsOf([]), []);
});

test("the download address names the card and the file, escaped", () => {
  assert.equal(downloadUrl("t 1", "f/2"), "/api/tasks/t%201/workbench/f%2F2/download");
});

test("a group row says how many files an execution wrote and their bytes together", () => {
  assert.deepEqual(summaryOf({ files: [{ size: 39 }, { size: 78 }] }), { files: 2, bytes: 117 });
  assert.deepEqual(summaryOf({ files: [] }), { files: 0, bytes: 0 });
});

test("the footer counts the executions, and takes the files and bytes the API summed", () => {
  assert.deepEqual(totalsOf({ executions: [{}, {}, {}], files: 5, bytes: 195 }), { executions: 3, files: 5, bytes: 195 });
  assert.deepEqual(totalsOf(null), { executions: 0, files: 0, bytes: 0 });
});

test("only the newest execution is open until the user chooses, and a choice wins either way", () => {
  const choices = new Map();
  const [a, b] = [{ execution_id: "a" }, { execution_id: "b" }];
  assert.equal(isExpanded(choices, a, 0), true);
  assert.equal(isExpanded(choices, b, 1), false);
  choices.set("a", false);
  choices.set("b", true);
  assert.equal(isExpanded(choices, a, 0), false);
  assert.equal(isExpanded(choices, b, 1), true);
});
