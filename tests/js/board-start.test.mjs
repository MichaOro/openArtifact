/* The start of the board (static/js/tasks/start-model.js): every request that does not need another one's answer is sent at once,
 * the cards are drawn after the rest is applied (no flash of unsorted cards), and the stream that opens next does not ask again. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { recoverAtOpen, startBoard } from "../../openartifact/static/js/tasks/start-model.js";

const NAMES = ["view", "states", "labels", "sort", "cards"];

/** A fake request layer: every request is a promise the test settles by hand; `log` holds what was asked and what was applied, in order. */
function fake() {
  const log = [];
  const pending = {};
  const requests = {};
  const apply = {};
  for (const name of NAMES) {
    requests[name] = () => {
      log.push(`ask ${name}`);
      return new Promise((resolve, reject) => {
        pending[name] = { resolve, reject };
      });
    };
    apply[name] = (answer) => log.push(`apply ${name}=${answer}`);
  }
  const draw = async (cards) => log.push(`draw ${await cards.catch((problem) => problem.message)}`); // the board shows a failure itself and does not throw
  let planned;
  const plans = new Promise((resolve) => {
    planned = resolve;
  });
  const tick = () => new Promise((resolve) => setImmediate(resolve));
  return { log, pending, requests, apply, draw, plans, planned, tick };
}

test("every request of the start is sent in the same turn, none waits for another one's answer", () => {
  const f = fake();
  startBoard({ requests: f.requests, apply: f.apply, planned: f.plans, draw: f.draw });
  assert.deepEqual(f.log, NAMES.map((name) => `ask ${name}`), "all five are in flight before any answer came");
});

test("the answers are applied in the old order and the cards are drawn last, however the answers arrive", async () => {
  const f = fake();
  const { done } = startBoard({ requests: f.requests, apply: f.apply, planned: f.plans, draw: f.draw });
  // the cards and the sort rule come first, the personal settings last
  f.pending.cards.resolve("C");
  f.pending.sort.resolve("S");
  f.pending.labels.resolve("L");
  f.pending.states.resolve("T");
  await f.tick();
  assert.deepEqual(f.log.filter((line) => !line.startsWith("ask")), [], "nothing is applied while the parts are not planned");
  f.planned();
  await f.tick();
  assert.deepEqual(f.log.filter((line) => !line.startsWith("ask")), [], "nothing is drawn or applied before the personal settings are there");
  f.pending.view.resolve("V");
  await done;
  assert.deepEqual(
    f.log.filter((line) => !line.startsWith("ask")),
    ["apply view=V", "apply states=T", "apply labels=L", "apply sort=S", "draw C"],
    "no card is drawn before the sort rule is applied",
  );
});

test("a request that failed is left out as before: the rest is applied and the cards are drawn", async () => {
  const f = fake();
  const { done } = startBoard({ requests: f.requests, apply: f.apply, planned: f.plans, draw: f.draw });
  f.planned();
  f.pending.view.reject(new Error("settings"));
  f.pending.states.resolve("T");
  f.pending.labels.reject(new Error("labels"));
  f.pending.sort.resolve("S");
  f.pending.cards.resolve("C");
  await done;
  assert.deepEqual(
    f.log.filter((line) => !line.startsWith("ask")),
    ["apply states=T", "apply sort=S", "draw C"],
  );
});

test("a failing apply does not stop the cards", async () => {
  const f = fake();
  f.apply.states = () => {
    throw new Error("cannot show");
  };
  const { done } = startBoard({ requests: f.requests, apply: f.apply, planned: f.plans, draw: f.draw });
  f.planned();
  for (const name of NAMES) f.pending[name].resolve(name);
  await done;
  assert.ok(f.log.includes("draw cards"));
  assert.ok(f.log.includes("apply labels=labels"));
});

test("the cards are handed to the board as the request, so a failure is the board's to show", async () => {
  const f = fake();
  let given;
  const { done } = startBoard({
    requests: f.requests,
    apply: f.apply,
    planned: f.plans,
    draw: async (cards) => {
      given = cards;
    },
  });
  f.planned();
  for (const name of NAMES.filter((n) => n !== "cards")) f.pending[name].resolve(name);
  f.pending.cards.reject(new Error("down"));
  await done;
  await assert.rejects(given, /down/);
});

test("the first open of the stream asks for nothing the start has asked for", async () => {
  const f = fake();
  const asked = [];
  const reloads = Object.fromEntries(["cards", "states", "labels", "sort"].map((name) => [name, () => asked.push(name)]));
  const started = startBoard({ requests: f.requests, apply: f.apply, planned: f.plans, draw: f.draw });
  recoverAtOpen(started, reloads); // the stream opens while the answers are on their way
  for (const name of NAMES) f.pending[name].resolve(name);
  f.planned();
  await started.done;
  await f.tick();
  assert.deepEqual(asked, [], "the cards (600 KB) are not asked twice");
  assert.equal(f.log.filter((line) => line === "ask cards").length, 1);
});

test("what the start could not read is asked again when the stream opens, also when it fails after the stream opened", async () => {
  const f = fake();
  const asked = [];
  const reloads = Object.fromEntries(["cards", "states", "labels", "sort"].map((name) => [name, () => asked.push(name)]));
  const started = startBoard({ requests: f.requests, apply: f.apply, planned: f.plans, draw: f.draw });
  f.pending.cards.reject(new Error("down")); // failed before the stream opened
  f.pending.view.resolve("V");
  f.pending.states.resolve("T");
  f.pending.labels.resolve("L");
  f.planned();
  await f.tick();
  recoverAtOpen(started, reloads);
  await f.tick();
  assert.deepEqual(asked, ["cards"]);
  f.pending.sort.reject(new Error("late")); // fails after the stream opened
  await started.done;
  await f.tick();
  assert.deepEqual(asked, ["cards", "sort"]);
});

test("a request that has no reload (the personal settings) is not asked again", async () => {
  const f = fake();
  const asked = [];
  const started = startBoard({ requests: f.requests, apply: f.apply, planned: f.plans, draw: f.draw });
  recoverAtOpen(started, { cards: () => asked.push("cards") });
  f.pending.view.reject(new Error("settings"));
  for (const name of NAMES.filter((n) => n !== "view")) f.pending[name].resolve(name);
  f.planned();
  await started.done;
  await f.tick();
  assert.deepEqual(asked, []);
});

test("the runs ask in the same turn as the cards, never hold the drawing, and are applied after it", async () => {
  const f = fake();
  f.requests.runs = () => {
    f.log.push("ask runs");
    return new Promise((resolve, reject) => {
      f.pending.runs = { resolve, reject };
    });
  };
  f.apply.runs = (answer) => f.log.push(`apply runs=${answer}`);
  const { done } = startBoard({ requests: f.requests, apply: f.apply, planned: f.plans, draw: f.draw });
  assert.deepEqual(f.log, [...NAMES, "runs"].map((name) => `ask ${name}`), "the runs are in flight with the cards");
  for (const name of NAMES) f.pending[name].resolve(name);
  f.planned();
  await done; // the runs have not answered: the board is drawn without them
  assert.ok(!f.log.includes("apply runs=R"));
  f.pending.runs.resolve("R");
  await f.tick();
  assert.equal(f.log.at(-1), "apply runs=R", "their marks follow the cards");
});

test("runs that cannot be read are left out and the board is still drawn", async () => {
  const f = fake();
  f.requests.runs = () => Promise.reject(new Error("no runs"));
  f.apply.runs = () => f.log.push("apply runs");
  const { done } = startBoard({ requests: f.requests, apply: f.apply, planned: f.plans, draw: f.draw });
  for (const name of NAMES) f.pending[name].resolve(name);
  f.planned();
  await done;
  await f.tick();
  assert.ok(f.log.includes("draw cards") && !f.log.includes("apply runs"));
});

test("what the first HTML answered is asked again, but only after the start has shown it (an earlier answer would be overwritten by the older one)", async () => {
  const f = fake();
  const asked = [];
  const reloads = Object.fromEntries(["cards", "states", "labels", "sort"].map((name) => [name, () => asked.push(name)]));
  const started = startBoard({ requests: f.requests, apply: f.apply, planned: f.plans, draw: f.draw });
  recoverAtOpen(started, reloads, ["states", "sort"], started.done);
  for (const name of NAMES) f.pending[name].resolve(name);
  await f.tick();
  assert.deepEqual(asked, [], "not before the answers are shown");
  f.planned();
  await started.done;
  await f.tick();
  assert.deepEqual(asked.sort(), ["sort", "states"], "the two the HTML answered, not labels or the cards");
});
