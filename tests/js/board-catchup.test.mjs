/* The two Board methods that write a card's data from outside the stream (`setWatched`, `setOpenQuestions`) apply an older event still waiting for the
 * frame first (board.js `this.feed.catchUp`), so the frame cannot draw that older event over the change (the waiting chip went missing). */
import assert from "node:assert/strict";
import { test } from "node:test";

/** Importing the board builds a few page-wide components (a menu on `document.body`): a stand-in element that accepts any call is enough. */
const element = () => new Proxy(function () {}, { get: (_, key) => (key === "hidden" ? false : element()), set: () => true, apply: () => element() });
globalThis.document = element();
globalThis.window = { addEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }), OpenArtifact: { keys: {}, storage: { read: () => null, write() {}, remove() {} } } };
const { Board } = await import("../../openartifact/static/js/tasks/board.js");
const { BoardFeed } = await import("../../openartifact/static/js/tasks/board-feed.js");

/** A board without a page: the real methods under test, the real feed, and a frame apply that stores the events as `upsert` does. */
function fake() {
  const frames = [];
  const board = Object.create(Board.prototype);
  board.tasks = new Map();
  board.cards = new Map();
  board.memo = { forget() {} };
  board.feed = new BoardFeed((change) => change.upserts.forEach((task) => board.tasks.set(task.id, task)), {
    frame: (callback) => frames.push(callback),
    cancelFrame() {},
    hidden: () => false,
  });
  return { board, runFrame: () => frames.shift()?.() };
}

test("setOpenQuestions keeps its count when a task.updated of the card still waits for the frame", () => {
  const { board, runFrame } = fake();
  board.tasks.set("a", { id: "a", open_questions: 0 });
  board.feed.upsert({ id: "a", open_questions: 0 }); // the task.updated that came before the task.questions event
  board.setOpenQuestions("a", 1);
  runFrame();
  assert.equal(board.tasks.get("a").open_questions, 1);
});

test("setWatched keeps the flag when a task.updated of the card still waits for the frame", () => {
  const { board, runFrame } = fake();
  board.tasks.set("a", { id: "a", watched: false });
  board.feed.upsert({ id: "a", watched: false });
  board.setWatched("a", true);
  runFrame();
  assert.equal(board.tasks.get("a").watched, true);
});

test("known gives a card whose task.created still waits for the frame, and nothing for a card that never came", () => {
  const { board } = fake();
  board.feed.upsert({ id: "a", parent_id: "p" }); // a task.created still waiting
  assert.equal(board.known("a").parent_id, "p");
  assert.equal(board.known("never"), undefined);
});

test("known reads a waiting card without applying the frame: the burst stays one draw", () => {
  const { board, runFrame } = fake();
  board.feed.upsert({ id: "a", parent_id: "p" });
  board.feed.upsert({ id: "b", parent_id: "q" });
  assert.equal(board.known("a").parent_id, "p");
  assert.equal(board.tasks.has("a"), false, "nothing was applied by the read");
  assert.equal(board.feed.pending(), 2);
  board.feed.remove("a");
  assert.equal(board.known("a"), undefined, "a card deleted while waiting is gone");
  runFrame();
  assert.equal(board.tasks.has("b"), true);
});
