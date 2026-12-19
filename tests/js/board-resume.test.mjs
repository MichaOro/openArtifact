/* A resume of the board draws only the cards whose render inputs changed (static/js/tasks/card-render-key.js, ADR-190 5.7). The board draws a card
 * through `memo.render(id, renderKey(task, context), draw)`; `draw` stands for `renderBody` here and is counted.
 * These tests pin the key and the memo themselves; that the board really goes through them (and that a reconnect does not clear the memo) is counted
 * in the browser by tests/e2e/test_board_reference_resume.py and tests/e2e/test_board_resume.py, which fail when board.js stops using the memo. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { CardRenderMemo, referencedNumbers, renderKey } from "../../openartifact/static/js/tasks/card-render-key.js";

const card = (n, extra = {}) => ({ id: `c${n}`, number: n, title: `Card ${n}`, lane_id: "l1", preview: `text of ${n}`, marks: { labels: [] }, updated_at: "2026-12-01T10:00:00Z", ...extra });

/** What the board hands in: the live state of titles, runs, locks and lanes. */
function board(cards) {
  const state = { runs: new Map(), locked: new Set(), styles: { l1: "normal" }, lanes: "[]", language: "en", marks: true, drawn: 0 };
  const memo = new CardRenderMemo();
  const context = (list) => {
    const titles = new Map(list.map((task) => [task.number, task.title]));
    return {
      titleOf: (number) => titles.get(number),
      runOf: (id) => state.runs.get(id),
      locked: (id) => state.locked.has(id),
      laneStyle: (lane) => state.styles[lane],
      lanes: state.lanes,
      language: state.language,
      marks: state.marks,
    };
  };
  /** One resume: the cards the server sent, drawn through the memo. */
  const resume = (list) => {
    const before = state.drawn;
    const given = context(list);
    for (const task of list) memo.render(task.id, renderKey(task, given), () => (state.drawn += 1));
    return state.drawn - before;
  };
  resume(cards);
  state.drawn = 0;
  return { state, memo, resume };
}

const cards73 = () => Array.from({ length: 73 }, (_, i) => card(i + 1));

test("a resume of 73 cards of which 3 changed makes exactly 3 renderBody calls", () => {
  const { resume } = board(cards73());
  const next = cards73();
  next[4] = card(5, { preview: "edited" });
  next[40] = card(41, { title: "renamed" });
  next[72] = card(73, { marks: { labels: [{ text: "x", tone: "red" }] } });
  assert.equal(resume(next), 3);
});

test("a resume of cards that are equal as a whole makes no renderBody call", () => {
  const { resume } = board(cards73());
  assert.equal(resume(cards73()), 0);
});

test("a new card is drawn and a card that was removed is drawn again when it returns", () => {
  const { resume, memo } = board(cards73());
  const list = cards73();
  list.push(card(74));
  assert.equal(resume(list), 1);
  memo.forget("c3");
  assert.equal(resume(list), 1);
});

test("rename card 12 and resume: a card that mentions #12 is redrawn, one that does not is not", () => {
  const list = [card(12), card(20, { preview: "see #12 for details" }), card(21, { preview: "see #13 for details" }), card(22)];
  const { resume } = board(list);
  const renamed = [card(12, { title: "Card twelve" }), card(20, { preview: "see #12 for details" }), card(21, { preview: "see #13 for details" }), card(22)];
  assert.equal(resume(renamed), 2, "card 12 itself (its title) and card 20 (it names #12); not 21, not 22");
});

test("a card whose references are in its marked segments is redrawn when a referenced card is renamed", () => {
  const segments = [{ text: "see #12", resolved: false }];
  const list = [card(12), card(30, { preview_segments: segments })];
  const { resume } = board(list);
  assert.deepEqual(referencedNumbers(list[1]), [12]);
  assert.equal(resume([card(12, { title: "other" }), card(30, { preview_segments: segments })]), 2);
});

test("a rule change, a state rename and a child move each redraw a card whose updated_at is unchanged", () => {
  const list = [card(1), card(2, { children_total: 2, children_done: 1 }), card(3)];
  const { resume } = board(list);
  const stamp = "2026-12-01T10:00:00Z";
  assert.equal(
    resume([card(1, { marks: { labels: [{ text: "late", tone: "red" }] }, updated_at: stamp }), card(2, { children_total: 2, children_done: 1 }), card(3)]),
    1,
    "a rule change: the marks changed, updated_at did not",
  );
  assert.equal(
    resume([card(1, { marks: { labels: [{ text: "late", tone: "red" }] } }), card(2, { children_total: 2, children_done: 1 }), card(3, { state_id: "s1", state_label: "Renamed" })]),
    1,
    "a state rename: the chip text changed, updated_at did not",
  );
  assert.equal(
    resume([card(1, { marks: { labels: [{ text: "late", tone: "red" }] } }), card(2, { children_total: 2, children_done: 2, all_children_done: true }), card(3, { state_id: "s1", state_label: "Renamed" })]),
    1,
    "a child moved to done: the progress of the parent changed, updated_at did not",
  );
});

test("the run and the lock of a card, the style of its lane and the lanes' meanings are part of the key", () => {
  const { resume, state } = board([card(1), card(2)]);
  state.runs.set("c1", { stage_name: "Review", status: "running" });
  assert.equal(resume([card(1), card(2)]), 1, "a run started on card 1");
  assert.equal(resume([card(1), card(2)]), 0);
  state.runs.set("c1", { stage_name: "Review", status: "done" });
  assert.equal(resume([card(1), card(2)]), 1, "the run changed its status");
  state.locked.add("c2");
  assert.equal(resume([card(1), card(2)]), 1, "card 2 is locked");
  state.styles.l1 = "finished";
  assert.equal(resume([card(1), card(2)]), 2, "the style of the lane both are in");
  state.lanes = '[["l1","done"]]';
  assert.equal(resume([card(1), card(2)]), 2, "what the lanes mean (the check mark of a parent)");
  state.marks = false;
  assert.equal(resume([card(1), card(2)]), 2, "the built-in marks stopped running");
  state.language = "de";
  assert.equal(resume([card(1), card(2)]), 2, "the language of the page");
});

test("clear draws every card the next time; a failing draw keeps the card for the next time", () => {
  const { resume, memo } = board(cards73());
  memo.clear();
  assert.equal(resume(cards73()), 73);
  const fresh = new CardRenderMemo();
  assert.throws(() => fresh.render("a", "k", () => { throw new Error("boom"); }));
  assert.equal(fresh.render("a", "k", () => {}), true, "it was not remembered as drawn");
});
