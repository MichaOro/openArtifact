/* Where the mapping explorer is and how wide (editor/explorer-model.js), and that nothing of it is stored. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const JS = "../../openartifact/static/js/editor/";
const M = await import(`${JS}explorer-model.js`);

test("below 640 px the explorer is a sheet whatever was chosen; from 640 px the choice counts", () => {
  assert.equal(M.modeFor(639, "docked"), "sheet");
  assert.equal(M.modeFor(639, "floating"), "sheet");
  assert.equal(M.modeFor(640, "docked"), "docked");
  assert.equal(M.modeFor(1280, "floating"), "floating");
  assert.equal(M.modeFor(1280, undefined), "docked", "anything but floating is docked");
});

test("the docked width stays between the minimum and a share of the room, and a value that is no number is the default", () => {
  assert.equal(M.clampWidth(100, 1000), M.MIN_WIDTH);
  assert.equal(M.clampWidth(900, 1000), 600);
  assert.equal(M.clampWidth(400, 1000), 400);
  assert.equal(M.clampWidth(NaN, 1000), M.DEFAULT_WIDTH);
  assert.equal(M.clampWidth(300, 100), M.MIN_WIDTH, "a room too small for the share still holds the minimum");
  assert.equal(M.clampWidth(300.4, 1000), 300, "whole pixels");
  assert.equal(M.clampWidth(Infinity, 1000), 600, "as wide as it may be");
});

test("dragging the splitter to the left makes the explorer wider, to the right narrower", () => {
  assert.equal(M.widthAfterDrag(340, 900, 860, 1000), 380);
  assert.equal(M.widthAfterDrag(340, 900, 950, 1000), 290);
  assert.equal(M.widthAfterDrag(340, 900, 0, 1000), 600, "not beyond the share");
});

test("the arrow keys on the splitter change the width by 16 px, Shift by 64 px; Home and End go to the ends; other keys are not used", () => {
  assert.equal(M.widthAfterKey(340, "ArrowLeft", false, 1000), 356);
  assert.equal(M.widthAfterKey(340, "ArrowRight", false, 1000), 324);
  assert.equal(M.widthAfterKey(340, "ArrowLeft", true, 1000), 404);
  assert.equal(M.widthAfterKey(340, "Home", false, 1000), M.MIN_WIDTH);
  assert.equal(M.widthAfterKey(340, "End", false, 1000), 600);
  assert.equal(M.widthAfterKey(340, "ArrowUp", false, 1000), null);
  assert.equal(M.widthAfterKey(340, "a", false, 1000), null);
});

test("the floating window starts where the docked explorer was, kept inside the viewport, else at the top right", () => {
  const view = { width: 1280, height: 800 };
  const size = M.floatSize(view);
  assert.deepEqual(size, { width: 360, height: 560 });
  assert.deepEqual(M.firstFloatPos({ left: 900, top: 150, width: 340 }, size, view), { x: 900, y: 150 });
  assert.deepEqual(M.firstFloatPos({ left: 1200, top: 700, width: 340 }, size, view), { x: 920, y: 240 }, "pulled inside");
  assert.deepEqual(M.firstFloatPos(null, size, view), { x: 904, y: 72 });
  assert.deepEqual(M.floatSize({ width: 300, height: 400 }), { width: 300, height: 368 }, "never larger than the viewport");
});

test("the moves of the window are the assistant's: the same clamp, drag and arrow steps", () => {
  const size = { width: 360, height: 560 };
  const view = { width: 1280, height: 800 };
  assert.deepEqual(M.clampPos({ x: -50, y: 9000 }, size, view), { x: 0, y: 240 });
  assert.deepEqual(M.dragPos({ x: 10, y: 10 }, { x: 100, y: 100 }, { x: 130, y: 90 }), { x: 40, y: 0 });
  assert.deepEqual(M.keyPos({ x: 100, y: 100 }, "ArrowLeft", false), { x: 84, y: 100 });
  assert.deepEqual(M.keyPos({ x: 100, y: 100 }, "ArrowDown", true), { x: 100, y: 164 });
  assert.equal(M.keyPos({ x: 100, y: 100 }, "Enter", false), null);
  assert.equal(M.canFloat(640), true);
  assert.equal(M.canFloat(639), false);
});

test("the modal windows are kept in the order they were opened, and the topmost is the last that is still open", () => {
  const [a, b, c] = ["a", "b", "c"];
  assert.deepEqual(M.modalOrder([], [a]), [a]);
  assert.deepEqual(M.modalOrder([a], [a, b]), [a, b]);
  assert.deepEqual(M.modalOrder([a, b], [b, a]), [a, b], "the document order does not matter for those that were there");
  assert.deepEqual(M.modalOrder([a, b], [a]), [a], "one closed");
  assert.deepEqual(M.modalOrder([a, b], [a, c]), [a, c]);
  assert.equal(M.topModal([a, b]), b);
  assert.equal(M.topModal([]), null);
});

test("nothing of the explorer is stored: its sources have no sessionStorage, no localStorage and no storage module", () => {
  for (const file of ["explorer.js", "explorer-model.js", "mapping-model.js"]) {
    const source = readFileSync(new URL(`${JS}${file}`, import.meta.url), "utf8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, ""); // the code, not what the comments say
    assert.doesNotMatch(source, /sessionStorage|localStorage|storage\.js|writeJson|readJson|indexedDB|document\.cookie/, file);
    assert.doesNotMatch(source, /\b(readDock|writeDock|readPos|writePos)\b/, `${file} does not use the assistant's storing functions`);
  }
});
