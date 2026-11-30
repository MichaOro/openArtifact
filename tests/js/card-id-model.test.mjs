/* The size and the lines of the card-number icons of a collapsed lane (components/card-id-model.js, card #213, ADR-115, owner's clarification):
 * ONE width for every icon, room for three digits whatever the numbers are, so nothing jumps; a number of four or more digits is spread over
 * lines of three digits counted from the right, and the lane's highest number decides how many lines every icon of that lane has. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { COLUMNS, idRows, layoutOf, plainText } from "../../openartifact/static/js/components/card-id-model.js";

test("every icon reserves room for three digits, even when the numbers have one or two", () => {
  assert.equal(COLUMNS, 3);
  for (const numbers of [[], [1], [5, 9], [50], [7, 42, 999], [500]]) {
    assert.deepEqual(layoutOf(numbers), { digits: layoutOf(numbers).digits, cols: 3, rows: 1, multiline: false }, JSON.stringify(numbers));
  }
});

test("the number of lines follows the highest number of the lane: groups of three digits from the right", () => {
  assert.deepEqual(layoutOf([1001]), { digits: 4, cols: 3, rows: 2, multiline: true });
  assert.deepEqual(layoutOf([5, 123456]), { digits: 6, cols: 3, rows: 2, multiline: true });
  assert.deepEqual(layoutOf([1234567]), { digits: 7, cols: 3, rows: 3, multiline: true }, "the format reaches any length");
  assert.equal(layoutOf([9999999999]).rows, 4);
});

test("the highest card leaving the lane takes the lines back", () => {
  assert.equal(layoutOf([8, 1001]).rows, 2);
  assert.equal(layoutOf([8]).rows, 1);
});

test("1, 2 and 3 digits are one line: the # in the first column, the digits at the right edge", () => {
  const one = layoutOf([999]);
  assert.deepEqual(idRows(7, one), [{ mark: "#", digits: "7" }]);
  assert.deepEqual(idRows(42, one), [{ mark: "#", digits: "42" }]);
  assert.deepEqual(idRows(999, one), [{ mark: "#", digits: "999" }]);
});

test("4 digits: #1001 is two lines, 1 over 001", () => {
  assert.deepEqual(idRows(1001, layoutOf([1001])), [
    { mark: "#", digits: "1" },
    { mark: "#", digits: "001" },
  ]);
});

test("6 digits: two full lines, 123 over 456", () => {
  assert.deepEqual(idRows(123456, layoutOf([123456])), [
    { mark: "#", digits: "123" },
    { mark: "#", digits: "456" },
  ]);
});

test("7 digits: three lines, 1 over 234 over 567", () => {
  assert.deepEqual(idRows(1234567, layoutOf([1234567])).map((row) => row.digits), ["1", "234", "567"]);
});

test("a shorter number in the same lane leaves its first lines empty and keeps the right edge", () => {
  const layout = layoutOf([1234567, 55]);
  assert.deepEqual(idRows(55, layout), [
    { mark: "", digits: "" },
    { mark: "", digits: "" },
    { mark: "#", digits: "55" },
  ]);
  assert.deepEqual(idRows(1001, layoutOf([1001, 7]))[1], { mark: "#", digits: "001" });
  assert.deepEqual(idRows(7, layoutOf([1001, 7])), [
    { mark: "", digits: "" },
    { mark: "#", digits: "7" },
  ]);
});

test("the plain text of a number, for the name of the icon", () => {
  assert.equal(plainText(1001), "#1001");
  assert.equal(plainText(7), "#7");
});
