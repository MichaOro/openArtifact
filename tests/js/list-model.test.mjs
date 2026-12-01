import assert from "node:assert/strict";
import { test } from "node:test";

const { ITEMS_SHOWN, ITEM_PREVIEW, itemText, listFields } = await import("../../openartifact/static/js/tasks/list-model.js");

test("the lists of a step are the fields of its data that are arrays with items, in the order of the data (card #237)", () => {
  const found = listFields({ count: 3, paths: ["a.py", "b.py", "c.py"], empty: [], text: "not a list", nested: { inner: [1] }, files: [{ path: "x" }] });
  assert.deepEqual(found.map((l) => [l.name, l.count]), [["paths", 3], ["files", 1]], "an empty list and an array deeper down are not shown");
  assert.deepEqual(found[0].items, ["a.py", "b.py", "c.py"]);
  assert.equal(found[1].items[0], '{"path":"x"}', "an object item is compact JSON");
});

test("data that is no object has no lists", () => {
  for (const data of [null, undefined, "text", 7, ["a"]]) assert.deepEqual(listFields(data), [], String(data));
});

test("an item is cut at 200 characters with an ellipsis, a short one is left alone, numbers and booleans read as JSON", () => {
  assert.equal(itemText("x".repeat(ITEM_PREVIEW)), "x".repeat(ITEM_PREVIEW));
  assert.equal(itemText("x".repeat(ITEM_PREVIEW + 1)), `${"x".repeat(ITEM_PREVIEW)}…`);
  assert.deepEqual([itemText(4), itemText(true), itemText(null)], ["4", "true", "null"]);
});

test("a long list shows its first 200 items and says how many are left", () => {
  const [list] = listFields({ items: Array.from({ length: 250 }, (_, i) => `n${i}`) });
  assert.equal(list.count, 250);
  assert.equal(list.items.length, ITEMS_SHOWN);
  assert.equal(list.items.at(-1), `n${ITEMS_SHOWN - 1}`);
  assert.equal(list.hidden, 50);
});
