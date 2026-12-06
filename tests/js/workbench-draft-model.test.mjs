/* The files of a card that is being created (static/js/tasks/workbench-draft-model.js): they stay in the browser's memory, with the limits of the
 * upload to a saved card, until the card exists and they are sent one by one. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { addFile, DEFAULT_LIMITS, limitsOf, removeFile, totalsOf, uploadAll } from "../../openartifact/static/js/tasks/workbench-draft-model.js";
import { UPLOAD_CLIENT_MAX } from "../../openartifact/static/js/tasks/workbench-model.js";

const bytes = (text) => new TextEncoder().encode(text);
const limits = { maxFiles: 3, maxFileBytes: 10, maxTotalBytes: 15 };

test("the limits are read from the run limits in KiB, and the defaults are those of the server", () => {
  assert.deepEqual(limitsOf({ workbench_max_files: 5, workbench_max_file_kib: 2, workbench_max_total_kib: 4 }), { maxFiles: 5, maxFileBytes: 2048, maxTotalBytes: 4096 });
  assert.deepEqual(limitsOf(null), DEFAULT_LIMITS);
  assert.equal(DEFAULT_LIMITS.maxFiles, 50);
  assert.equal(DEFAULT_LIMITS.maxFileBytes, 1024 * 1024);
  assert.equal(DEFAULT_LIMITS.maxTotalBytes, 5 * 1024 * 1024);
});

test("a text file is added with its bytes, and the list keeps the order of adding", () => {
  const one = addFile([], { name: "a.txt", bytes: bytes("hello") }, limits);
  assert.equal(one.problem, null);
  const two = addFile(one.files, { name: "b.md", bytes: bytes("x") }, limits);
  assert.deepEqual(two.files.map((f) => f.name), ["a.txt", "b.md"]);
  assert.equal(two.files[0].bytes.length, 5);
  assert.deepEqual(totalsOf(two.files), { files: 2, bytes: 6 });
});

test("a name that is taken is refused, and case does not tell names apart (as on the server)", () => {
  const first = addFile([], { name: "A.md", bytes: bytes("1") }, limits).files;
  const again = addFile(first, { name: "a.md", bytes: bytes("2") }, limits);
  assert.deepEqual(again.problem, { code: "name_taken", name: "a.md" });
  assert.equal(again.files, first, "the list stays as it was");
});

test("a file that is bigger than one file may be is refused with its size and the limit", () => {
  const result = addFile([], { name: "big.txt", bytes: bytes("x".repeat(11)) }, limits);
  assert.deepEqual(result.problem, { code: "too_large", name: "big.txt", size: 11, max: 10 });
  assert.deepEqual(result.files, []);
});

test("the largest file the window sends at all is the one of a saved card, whatever the setting says", () => {
  const huge = { maxFiles: 3, maxFileBytes: UPLOAD_CLIENT_MAX * 2, maxTotalBytes: UPLOAD_CLIENT_MAX * 4 };
  const result = addFile([], { name: "big.txt", bytes: { length: UPLOAD_CLIENT_MAX + 1 } }, huge);
  assert.equal(result.problem.code, "too_large");
  assert.equal(result.problem.max, UPLOAD_CLIENT_MAX);
});

test("a file that is not text is refused: invalid UTF-8 and a NUL", () => {
  assert.equal(addFile([], { name: "x.bin", bytes: new Uint8Array([0xff, 0xfe, 0x41]) }, limits).problem.code, "binary");
  assert.equal(addFile([], { name: "y.txt", bytes: new Uint8Array([0x41, 0x00, 0x42]) }, limits).problem.code, "binary");
  assert.equal(addFile([], { name: "ä.txt", bytes: bytes("äöü") }, limits).problem, null, "valid UTF-8 with accents is text");
});

test("a file without a name is refused", () => {
  assert.equal(addFile([], { name: "  ", bytes: bytes("x") }, limits).problem.code, "empty_name");
});

test("no more files than the limit and no more bytes together than the limit", () => {
  let files = [];
  for (const name of ["a", "b", "c"]) files = addFile(files, { name, bytes: bytes("x") }, limits).files;
  assert.deepEqual(addFile(files, { name: "d", bytes: bytes("x") }, limits).problem, { code: "too_many", name: "d", max: 3 });
  const full = addFile(addFile([], { name: "a", bytes: bytes("x".repeat(10)) }, limits).files, { name: "b", bytes: bytes("y".repeat(6)) }, limits);
  assert.deepEqual(full.problem, { code: "total_too_large", name: "b", max: 15 });
});

test("a file is taken out of the list by its name and the others stay", () => {
  const files = addFile(addFile([], { name: "a", bytes: bytes("1") }, limits).files, { name: "b", bytes: bytes("2") }, limits).files;
  assert.deepEqual(removeFile(files, "a").map((f) => f.name), ["b"]);
  assert.deepEqual(removeFile(files, "zz").map((f) => f.name), ["a", "b"]);
});

test("the files are sent one after the other under their names, and a failed one is listed while the rest still go", async () => {
  const files = ["a", "b", "c"].map((name) => ({ name, bytes: bytes(name) }));
  const sent = [];
  const failed = await uploadAll(files, async (file) => {
    sent.push(file.name);
    if (file.name === "b") throw Object.assign(new Error("x"), { detail: "no room" });
  });
  assert.deepEqual(sent, ["a", "b", "c"], "one after the other, in order");
  assert.deepEqual(failed, [{ name: "b", reason: "no room" }]);
});

test("nothing to send is nothing failed", async () => {
  assert.deepEqual(await uploadAll([], async () => assert.fail("no file, no request")), []);
});
