import assert from "node:assert/strict";
import { test } from "node:test";

const m = await import("../../openartifact/static/js/components/colour-model.js");

test("a hex colour is written as upper-case #RRGGBB, short forms widened, the # optional", () => {
  assert.equal(m.normaliseHex("#2e7d32"), "#2E7D32");
  assert.equal(m.normaliseHex("2E7D32"), "#2E7D32");
  assert.equal(m.normaliseHex(" #abc "), "#AABBCC");
  for (const bad of ["", "#12", "#12345", "#GGGGGG", "red", "#2E7D32AA", null, undefined, 12]) assert.equal(m.normaliseHex(bad), null, String(bad));
});

test("the parts of a colour and the colour of a CSS value", () => {
  assert.deepEqual(m.rgbOf("#FF8000"), [255, 128, 0]);
  assert.equal(m.rgbOf("nope"), null);
  assert.equal(m.hexOfCss("rgb(46, 125, 50)"), "#2E7D32");
  assert.equal(m.hexOfCss("rgba(0, 0, 0, 0.5)"), "#000000");
  assert.equal(m.hexOfCss("rgba(0, 0, 0, 0)"), null, "a transparent background is no colour to read against");
  assert.equal(m.hexOfCss("transparent"), null);
});

test("the contrast follows WCAG: black on white is 21, a colour with itself 1, the order does not matter", () => {
  assert.equal(Math.round(m.contrast("#000000", "#FFFFFF")), 21);
  assert.equal(m.contrast("#2E7D32", "#2E7D32"), 1);
  assert.equal(m.contrast("#2E7D32", "#FFFFFF"), m.contrast("#FFFFFF", "#2E7D32"));
  assert.ok(Math.abs(m.contrast("#777777", "#FFFFFF") - 4.48) < 0.02, "grey 777 on white is just under 4.5");
  assert.equal(m.contrast("x", "#FFFFFF"), null);
});

test("a chip's text colour is the ink that reads on its soft fill, on the page it lies on", () => {
  assert.equal(m.blend("#000000", "#FFFFFF", 0.5), "#808080");
  assert.equal(m.blend("#2E7D32", "#FFFFFF", 0), "#FFFFFF");
  assert.equal(m.blend("nope", "#FFFFFF", 0.5), null);
  assert.equal(m.chipInk("#2E7D32", "#FFFFFF"), "#000000", "a dark colour at 32% on white is a light fill: black reads");
  assert.equal(m.chipInk("#2E7D32", "#101018"), "#FFFFFF", "on a dark page the same fill is dark: white reads");
  assert.ok(m.contrast(m.blend("#C0392B", "#FFFFFF", 0.32), m.chipInk("#C0392B", "#FFFFFF")) >= m.READABLE);
  assert.equal(m.chipInk("x"), null);
});

test("the readable ink on a colour", () => {
  assert.equal(m.inkOn("#FFEB3B"), "#000000");
  assert.equal(m.inkOn("#1A237E"), "#FFFFFF");
  assert.ok(m.READABLE > 4 && m.READABLE < 5);
});
