/* The two Board methods that write a card's data from outside the stream (`setWatched`, `setOpenQuestions`) first catch up (`feed.catchUp`: the event still
 * waiting for the frame is applied) and then write into the board's card, so the frame cannot draw that older event over the change (the waiting chip went
 * missing). A reader of the stream (`known`) does the opposite: it peeks at the queue and applies nothing. */
import assert from "node:assert/strict";
import { test } from "node:test";

/** Importing the board builds a few page-wide components (a menu on `document.body`): a stand-in element that accepts any call is enough. */
const element = () => new Proxy(function () {}, { get: (_, key) => (key === "hidden" ? false : element()), set: () => true, apply: () => element() });
globalThis.document = element();
globalThis.window = { addEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }), OpenArtifact: { keys: {}, storage: { read: () => null, write() {}, remove() {} } } };
const { Board } = await import("../../openartifact/static/js/tasks/board.js");
const { BoardFeed } = await import("../../openartifact/static/js/tasks/board-feed.js");

/** A board without a page: the real methods under test, the real feed, and a frame apply that stores the events as `upsert` does (it keeps a `watched` the event lacks). */
function fake() {
  const frames = [];
  const board = Object.create(Board.prototype);
  board.tasks = new Map();
  board.cards = new Map();
  board.memo = { forget() {} };
  const apply = (task) => {
    const previous = board.tasks.get(task.id);
    if (task.watched == null && previous) task.watched = previous.watched; // as `Board.upsert`: an event keeps the flag the board knows
    board.tasks.set(task.id, task);
  };
  board.feed = new BoardFeed((change) => change.upserts.forEach(apply), {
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

test("setWatched(false) of a watched card still holds when its waiting task.updated carries no watched flag", () => {
  const { board, runFrame } = fake();
  board.tasks.set("a", { id: "a", title: "old", watched: true });
  board.feed.upsert({ id: "a", title: "x" }); // an event carries no `watched`
  board.setWatched("a", false);
  runFrame();
  assert.equal(board.tasks.get("a").watched, false);
});

test("setWatched(true) of an unwatched card still holds when its waiting task.updated carries no watched flag", () => {
  const { board, runFrame } = fake();
  board.tasks.set("a", { id: "a", title: "old", watched: false });
  board.feed.upsert({ id: "a", title: "x" });
  board.setWatched("a", true);
  runFrame();
  assert.equal(board.tasks.get("a").watched, true);
});

test("setOpenQuestions still holds when the waiting task.updated carries no open_questions", () => {
  const { board, runFrame } = fake();
  board.tasks.set("a", { id: "a", title: "old", open_questions: 2 });
  board.feed.upsert({ id: "a", title: "x" });
  board.setOpenQuestions("a", 0);
  runFrame();
  assert.equal(board.tasks.get("a").open_questions, 0);
});
