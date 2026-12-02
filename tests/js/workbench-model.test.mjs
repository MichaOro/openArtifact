/* The pure parts of the Workbench view (static/js/tasks/workbench-model.js, card #241): the tree of one execution's files, sizes in words. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { downloadUrl, findFile, isEmpty, isExpanded, isNameTaken, nameToOffer, removeUrl, rowsOf, sizeText, summaryOf, toBase64, totalsOf, treeOf, UPLOAD_CLIENT_MAX, UPLOAD_GROUP, uploadBody, uploadsExpanded, uploadUrl } from "../../openartifact/static/js/tasks/workbench-model.js";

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

// ── the uploads (card #368) ─────────────────────────────────────────

test("an uploaded file is found by its id like the file of an execution", () => {
  const data = { executions: [{ files: [file("a", "1")] }], uploads: [file("u.md", "7")] };
  assert.equal(findFile(data, "7").path, "u.md");
  assert.equal(findFile(data, "1").path, "a");
  assert.equal(findFile({ executions: [] }, "7"), null, "an answer without the list of uploads is no error");
});

test("the window is empty only when there is neither an execution with files nor an upload", () => {
  assert.equal(isEmpty(null), true);
  assert.equal(isEmpty({ executions: [], uploads: [] }), true);
  assert.equal(isEmpty({ executions: [], uploads: [file("u.md")] }), false);
  assert.equal(isEmpty({ executions: [{ files: [] }], uploads: [] }), false);
});

test("the group of uploads is open until the user folds it, and the choice of one group does not touch another", () => {
  const choices = new Map();
  assert.equal(uploadsExpanded(choices), true);
  choices.set(UPLOAD_GROUP, false);
  assert.equal(uploadsExpanded(choices), false);
  assert.equal(isExpanded(choices, { execution_id: "e1" }, 1), false);
  assert.equal(isExpanded(choices, { execution_id: "e1" }, 0), true);
});

test("bytes become base64 as the server reads them, also for text with umlauts and for a large file", () => {
  assert.equal(toBase64(new TextEncoder().encode("Hello World")), "SGVsbG8gV29ybGQ=");
  assert.equal(toBase64(new Uint8Array(0)), "");
  const text = "Grüße 世界";
  assert.equal(Buffer.from(toBase64(new TextEncoder().encode(text)), "base64").toString("utf8"), text);
  const large = new Uint8Array(200000).fill(65);
  assert.equal(Buffer.from(toBase64(large), "base64").length, 200000);
  assert.equal(UPLOAD_CLIENT_MAX, 10 * 1024 * 1024);
});

test("the upload request carries the name and the base64 content, and the addresses are escaped", () => {
  assert.deepEqual(JSON.parse(uploadBody("a b.md", new TextEncoder().encode("x"))), { name: "a b.md", content_base64: "eA==" });
  assert.equal(uploadUrl("t 1"), "/api/tasks/t%201/workbench/upload");
  assert.equal(removeUrl("t 1", "f/2"), "/api/tasks/t%201/workbench/f%2F2");
});

test("a refused name is told from other refusals by status and code, and the free name the server offered is the one to start with", () => {
  const taken = { status: 409, code: "name_taken", body: { suggestion: "Plan-1.md" } };
  assert.equal(isNameTaken(taken), true);
  assert.equal(isNameTaken({ status: 409, code: "not_an_upload" }), false);
  assert.equal(isNameTaken({ status: 422, code: "name_taken" }), false);
  assert.equal(isNameTaken(null), false);
  assert.equal(nameToOffer(taken, "Plan.md"), "Plan-1.md");
  assert.equal(nameToOffer({ status: 409, code: "name_taken", body: {} }, "Plan.md"), "Plan.md", "no suggestion (a folder clash): the name stays to be changed");
  assert.equal(nameToOffer(null, "Plan.md"), "Plan.md");
});
