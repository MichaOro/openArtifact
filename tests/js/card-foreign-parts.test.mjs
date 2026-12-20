/* What the foreign parts of the card slots answer is part of what a card's render reads (card-render-key.js, board-parts.js, ADR-190 5.7): a card is
 * drawn again when a chip or a button of another distribution answers differently, and with no foreign part nothing is asked and the key is as it was. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { CardRenderMemo, renderKey } from "../../openartifact/static/js/tasks/card-render-key.js";
import { cardActionsOf, cardChipsOf, foreignStamp } from "../../openartifact/static/js/tasks/board-parts.js";

const task = { id: "c1", number: 1, title: "One", lane_id: "l1", preview: "text", marks: { labels: [] } };
const context = (extra = {}) => ({ titleOf: () => undefined, runOf: () => undefined, locked: () => false, laneStyle: () => "normal", lanes: "[]", language: "en", marks: true, ...extra });
const parts = (cardFns = [], actionFns = []) => ({ cardFns, actionFns });

test("with no foreign part nothing is asked and the key is the key of a board that knows no foreign part", () => {
  let asked = 0;
  const none = foreignStamp(parts(), task, null);
  assert.equal(none, null);
  const key = renderKey(task, context({ foreign: (t, card) => (asked++, foreignStamp(parts(), t, card)) }));
  assert.equal(key, renderKey(task, context()));
  assert.equal(asked, 1, "the context is asked, the parts are not");
});

test("a chip that answers differently changes the key, one that answers the same does not", () => {
  let answer = "old";
  const fns = [() => ({ text: answer })];
  const keyOf = () => renderKey(task, context({ foreign: (t, card) => foreignStamp(parts(fns), t, card) }));
  const before = keyOf();
  assert.equal(keyOf(), before);
  answer = "new";
  assert.notEqual(keyOf(), before);
});

test("the tone, the colour and the title of a chip are part of the key", () => {
  const stampOf = (chip) => foreignStamp(parts([() => chip]), task, null);
  const base = stampOf({ text: "a" });
  for (const changed of [{ text: "a", tone: "red" }, { text: "a", hex: "#fff" }, { text: "a", title: "why" }, [{ text: "a" }, { text: "b" }]]) {
    assert.notEqual(stampOf(changed), base);
  }
});

test("an action's icon and label are part of the key, the identity of its run function is not", () => {
  const stampOf = (action) => foreignStamp(parts([], [() => action]), task, null);
  const base = stampOf({ icon: "tag", label: "Open", run: () => {} });
  assert.equal(stampOf({ icon: "tag", label: "Open", run: () => 1 }), base);
  assert.notEqual(stampOf({ icon: "tag", label: "Close", run: () => {} }), base);
  assert.notEqual(stampOf({ icon: "bin", label: "Open", run: () => {} }), base);
});

test("a part that throws, an answer that is no chip and an action without run are treated as the render treats them: left out", () => {
  const log = console.error;
  console.error = () => {};
  try {
    const boom = () => {
      throw new Error("no");
    };
    assert.deepEqual(cardChipsOf([boom, () => null, () => ({ text: 3 }), () => [{ text: "ok" }, null]], task, null), [{ text: "ok" }]);
    assert.deepEqual(cardActionsOf([boom, () => null, () => ({ label: "x" })], task), []);
    assert.equal(foreignStamp(parts([boom], [boom]), task, null), JSON.stringify([[], []]));
  } finally {
    console.error = log;
  }
});

test("the parts get the task and the card; a resume draws a card again exactly when the answers differ", () => {
  let answer = "a";
  const seen = [];
  const fns = [(given, card) => (seen.push([given, card]), { text: answer })];
  const memo = new CardRenderMemo();
  const element = {};
  let drawn = 0;
  const resume = () => memo.render(task.id, renderKey(task, context({ foreign: (t, card) => foreignStamp(parts(fns), t, card) }), element), () => (drawn += 1));
  assert.equal(resume(), true);
  assert.equal(resume(), false);
  answer = "b";
  assert.equal(resume(), true);
  assert.equal(drawn, 2);
  assert.deepEqual(seen[0], [task, element]);
});
