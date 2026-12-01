/* The dock state of the assistant panel (assistant/dock-model.js, card #277): docked or floating, and where the window lies. */
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { test } from "node:test";

const JS = "../../openartifact/static/js/";
const {
  DOCK_KEY, POS_KEY, STEP, STEP_BIG, canFloat, clampPos, defaultPos, dragPos, keyPos, readDock, readPos, writeDock, writePos,
} = await import(`${JS}assistant/dock-model.js`);

/** A stand-in for sessionStorage. */
function memory(initial = {}) {
  const data = new Map(Object.entries(initial));
  return { getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, String(v)), data };
}

const SIZE = { width: 448, height: 576 };
const VIEW = { width: 1280, height: 800 };

test("the keys are the ones the script before first paint reads", () => {
  assert.equal(DOCK_KEY, "oa.assistant.dock");
  assert.equal(POS_KEY, "oa.assistant.pos");
  const theme = readFileSync(new URL(`${JS}theme.js`, import.meta.url), "utf8");
  assert.match(theme, /assistantDock: "oa\.assistant\.dock"/);
  assert.match(theme, /assistantPos: "oa\.assistant\.pos"/);
  const early = readFileSync(new URL(`${JS}assistant/early.js`, import.meta.url), "utf8");
  assert.match(early, /keys\.assistantDock/);
  assert.match(early, /keys\.assistantPos/);
});

test("nothing stored is docked, and the place is none", () => {
  assert.equal(readDock(memory()), "docked");
  assert.equal(readPos(memory()), null);
  assert.equal(readDock(null), "docked");
  assert.equal(readPos(undefined), null);
});

test("the dock state is read back, and only 'floating' counts as floating", () => {
  const storage = memory();
  writeDock(storage, "floating");
  assert.equal(storage.data.get(DOCK_KEY), "floating");
  assert.equal(readDock(storage), "floating");
  writeDock(storage, "docked");
  assert.equal(readDock(storage), "docked");
  for (const garbage of ["", "FLOATING", "1", "true", "undocked", "{}"]) assert.equal(readDock(memory({ [DOCK_KEY]: garbage })), "docked", garbage);
});

test("the place is stored as JSON with whole numbers and read back", () => {
  const storage = memory();
  writePos(storage, { x: 12.6, y: 40.2 });
  assert.deepEqual(JSON.parse(storage.data.get(POS_KEY)), { x: 13, y: 40 });
  assert.deepEqual(readPos(storage), { x: 13, y: 40 });
  assert.deepEqual(readPos(memory({ [POS_KEY]: '{"x":-5,"y":0}' })), { x: -5, y: 0 }); // clamping is for the caller
});

test("a garbage place falls back to none, never to an error", () => {
  const garbage = ["", "x", "{", "null", "7", '"a"', "[1,2]", "{}", '{"x":1}', '{"x":"1","y":"2"}', '{"x":null,"y":2}', '{"x":1,"y":true}', '{"x":1e999,"y":2}', "[]"];
  for (const raw of garbage) assert.equal(readPos(memory({ [POS_KEY]: raw })), null, raw);
});

test("a storage that throws is no error: docked, no place, the write is dropped", () => {
  const broken = { getItem() { throw new Error("denied"); }, setItem() { throw new Error("full"); } };
  assert.equal(readDock(broken), "docked");
  assert.equal(readPos(broken), null);
  assert.doesNotThrow(() => writeDock(broken, "floating"));
  assert.doesNotThrow(() => writePos(broken, { x: 1, y: 2 }));
});

test("clamp: a place inside stays, each of the four edges pulls the window back", () => {
  assert.deepEqual(clampPos({ x: 100, y: 50 }, SIZE, VIEW), { x: 100, y: 50 });
  assert.deepEqual(clampPos({ x: -30, y: 50 }, SIZE, VIEW), { x: 0, y: 50 }); // left
  assert.deepEqual(clampPos({ x: 100, y: -30 }, SIZE, VIEW), { x: 100, y: 0 }); // top
  assert.deepEqual(clampPos({ x: 2000, y: 50 }, SIZE, VIEW), { x: 1280 - 448, y: 50 }); // right
  assert.deepEqual(clampPos({ x: 100, y: 2000 }, SIZE, VIEW), { x: 100, y: 800 - 576 }); // bottom
  assert.deepEqual(clampPos({ x: -1, y: 9999 }, SIZE, VIEW), { x: 0, y: 224 }); // two at once
});

test("clamp: exactly at an edge is inside, one pixel over is pulled back", () => {
  assert.deepEqual(clampPos({ x: 832, y: 224 }, SIZE, VIEW), { x: 832, y: 224 });
  assert.deepEqual(clampPos({ x: 833, y: 225 }, SIZE, VIEW), { x: 832, y: 224 });
});

test("clamp: a viewport smaller than the window leaves the top left corner at 0", () => {
  assert.deepEqual(clampPos({ x: 300, y: 300 }, SIZE, { width: 400, height: 500 }), { x: 0, y: 0 });
  assert.deepEqual(clampPos({ x: -300, y: -300 }, SIZE, { width: 400, height: 500 }), { x: 0, y: 0 });
  assert.deepEqual(clampPos({ x: 10, y: 10 }, { width: 400, height: 500 }, { width: 400, height: 500 }), { x: 0, y: 0 }); // exactly as big
});

test("clamp: values that are no numbers count as 0, fractions become whole pixels", () => {
  assert.deepEqual(clampPos({ x: NaN, y: undefined }, SIZE, VIEW), { x: 0, y: 0 });
  assert.deepEqual(clampPos(null, SIZE, VIEW), { x: 0, y: 0 });
  assert.deepEqual(clampPos({ x: Infinity, y: 10.5 }, SIZE, VIEW), { x: 0, y: 11 }); // Infinity is no usable value
  assert.deepEqual(clampPos({ x: 10.4, y: 10.6 }, SIZE, VIEW), { x: 10, y: 11 });
});

test("the default place is where the docked panel was, so the first undock does not jump", () => {
  assert.deepEqual(defaultPos({ left: 240, top: 0 }, SIZE, VIEW), { x: 240, y: 0 });
  assert.deepEqual(defaultPos({ left: 68, top: 0 }, SIZE, VIEW), { x: 68, y: 0 });
  assert.deepEqual(defaultPos({ left: 1200, top: 700 }, SIZE, VIEW), { x: 832, y: 224 }); // kept inside
  assert.deepEqual(defaultPos(null, SIZE, VIEW), { x: 0, y: 0 });
});

test("a drag moves by the distance of the pointer; the keys by 16 px, with Shift by 64 px", () => {
  assert.deepEqual(dragPos({ x: 100, y: 100 }, { x: 10, y: 10 }, { x: 40, y: -5 }), { x: 130, y: 85 });
  assert.equal(STEP, 16);
  assert.equal(STEP_BIG, 64);
  assert.deepEqual(keyPos({ x: 100, y: 100 }, "ArrowLeft", false), { x: 84, y: 100 });
  assert.deepEqual(keyPos({ x: 100, y: 100 }, "ArrowRight", false), { x: 116, y: 100 });
  assert.deepEqual(keyPos({ x: 100, y: 100 }, "ArrowUp", false), { x: 100, y: 84 });
  assert.deepEqual(keyPos({ x: 100, y: 100 }, "ArrowDown", false), { x: 100, y: 116 });
  assert.deepEqual(keyPos({ x: 100, y: 100 }, "ArrowDown", true), { x: 100, y: 164 });
  assert.deepEqual(keyPos({ x: 100, y: 100 }, "ArrowLeft", true), { x: 36, y: 100 });
  assert.equal(keyPos({ x: 100, y: 100 }, "Enter", false), null);
  assert.equal(keyPos({ x: 100, y: 100 }, "a", true), null);
});

test("the window can float from 640 px, not below (the phone is the whole screen)", () => {
  assert.equal(canFloat(639), false);
  assert.equal(canFloat(639.9), false);
  assert.equal(canFloat(640), true);
  assert.equal(canFloat(1280), true);
});

test("no assistant source uses localStorage: the state of the window is for the tab only", () => {
  const dir = new URL(`${JS}assistant/`, import.meta.url);
  const files = readdirSync(dir).filter((name) => name.endsWith(".js"));
  assert.ok(files.includes("dock.js") && files.includes("dock-model.js"));
  for (const file of files) {
    const source = readFileSync(new URL(file, dir), "utf8");
    assert.doesNotMatch(source, /localStorage/, file);
  }
});
