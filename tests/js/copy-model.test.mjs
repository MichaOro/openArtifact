import assert from "node:assert/strict";
import test from "node:test";
import {
  MIN_LENGTH,
  SCROLL_TOLERANCE,
  blockText,
  isScrollable,
  runsPast,
  shouldExpand,
  shouldOffer,
} from "../../openartifact/static/js/components/copy-model.js";

test("a text gets a copy button when it is long or has several lines; a short single line and an empty text do not", () => {
  assert.equal(shouldOffer(""), false);
  assert.equal(shouldOffer("   \n  "), false, "only white space is nothing to copy");
  assert.equal(shouldOffer(undefined), false);
  assert.equal(shouldOffer("a name"), false);
  assert.equal(shouldOffer("x".repeat(MIN_LENGTH - 1)), false);
  assert.equal(shouldOffer("x".repeat(MIN_LENGTH)), true);
  assert.equal(shouldOffer("one\ntwo"), true, "two lines are quicker to copy than to select");
  assert.equal(shouldOffer("short\n"), false, "the newline at the end of an output is not a second line");
});

test("a field that is never short (a prompt) gets the button as soon as it holds something", () => {
  assert.equal(shouldOffer("Hi", { always: true }), true);
  assert.equal(shouldOffer("", { always: true }), false);
  assert.equal(shouldOffer("x".repeat(30), { minLength: 20 }), true, "the length is a setting");
});

test("the text of a block is the current value of a field, else the whole text content (never what is merely visible)", () => {
  assert.equal(blockText({ value: "typed", textContent: "ignored" }), "typed");
  assert.equal(blockText({ textContent: "all of the text" }), "all of the text");
  assert.equal(blockText({ value: "", textContent: "x" }), "", "an emptied field is empty");
  assert.equal(blockText(null), "");
});

test("a box scrolls when its content is higher than its room by more than the tolerance (a border or a rounded height is no scrollbar)", () => {
  assert.equal(isScrollable(300, 200), true);
  assert.equal(isScrollable(200, 200), false, "the content fits exactly");
  assert.equal(isScrollable(201, 200), false, "one pixel of rounding is no scrollbar");
  assert.equal(isScrollable(200 + SCROLL_TOLERANCE, 200), false, "the tolerance itself still fits");
  assert.equal(isScrollable(200 + SCROLL_TOLERANCE + 1, 200), true);
  assert.equal(isScrollable(240, 200, 50), false, "a wider tolerance can be given");
});

test("a block in a box that scrolls is cut off when it starts in view and ends beyond it, wherever the box has scrolled to", () => {
  assert.equal(runsPast(100, 600, 400), true, "starts in view, ends below the fold");
  assert.equal(runsPast(100, 200, 400), false, "a short block above the fold is whole, the box scrolls for other reasons");
  assert.equal(runsPast(500, 600, 400), false, "a block that starts below the fold is not cut off by it");
  assert.equal(runsPast(0, 401, 400), false, "a pixel too high is rounding");
  assert.equal(runsPast(0, 403, 400), true);
});

test("the expand control needs the copy button, a scrollbar, and a window that is not the reader itself", () => {
  assert.equal(shouldExpand({ copyShown: true, scrolls: true }), true);
  assert.equal(shouldExpand({ copyShown: true, scrolls: false }), false, "a text that fits is not expanded");
  assert.equal(shouldExpand({ copyShown: false, scrolls: true }), false, "it belongs next to the copy button");
  assert.equal(shouldExpand({ copyShown: true, scrolls: true, expand: false }), false, "the reader does not expand its own text again");
});
