/* The tokens of an answer in the assistant panel (assistant/chat-model.js): the sum of a question under its last answer, the split for the
 * tooltip, the live number while the question is worked on, and the way a number is written. */
import assert from "node:assert/strict";
import { test } from "node:test";

const model = await import("../../openartifact/static/js/assistant/chat-model.js");
const { buildItems, eventUsage, formatCount, liveUsage, questionUsage, roundUsage, sumUsage } = model;

const user = (seq, text) => ({ seq, role: "user", text, tool_calls: [], tokens: 0, prompt_tokens: null, completion_tokens: null });
const round = (seq, text, usage = {}, calls = []) => ({ seq, role: "assistant", text, tool_calls: calls, tokens: 0, prompt_tokens: null, completion_tokens: null, ...usage });
const tool = (seq, text) => ({ seq, role: "tool", text, tool_calls: [], tokens: 0, prompt_tokens: null, completion_tokens: null });
const call = { name: "list_pipelines", arguments: "{}", ok: true };
const split = (inn, out) => ({ tokens: inn + out, prompt_tokens: inn, completion_tokens: out });
const usageOf = (items) => items.map((item) => item.usage ?? null);

test("a round counts input plus output; a round with only a total counts the total without a split; a round with nothing counts nothing", () => {
  assert.deepEqual(roundUsage(round(2, "x", split(345, 34))), { total: 379, in: 345, out: 34, split: true });
  assert.deepEqual(roundUsage(round(2, "x", { tokens: 456 })), { total: 456, in: 0, out: 0, split: false });
  assert.deepEqual(roundUsage(round(2, "x", { tokens: 0 })), { total: 0, in: 0, out: 0, split: false });
  assert.deepEqual(roundUsage(round(2, "x")), { total: 0, in: 0, out: 0, split: false });
  assert.deepEqual(roundUsage(user(1, "hi")), { total: 0, in: 0, out: 0, split: false });
  assert.equal(roundUsage(round(2, "x", { prompt_tokens: 5, completion_tokens: null, tokens: 5 })).total, 5);
});

test("rounds add up, and the split is kept only when every round that counted has one", () => {
  assert.deepEqual(sumUsage([roundUsage(round(2, "", split(100, 10))), roundUsage(round(3, "x", split(150, 20)))]), { total: 280, in: 250, out: 30, split: true });
  assert.deepEqual(sumUsage([roundUsage(round(2, "", split(100, 10))), roundUsage(round(3, "x", { tokens: 70 }))]).split, false);
  assert.equal(sumUsage([roundUsage(round(2, "", split(100, 10))), roundUsage(round(3, "x"))]).split, true, "a round that counted nothing does not take the split away");
  assert.deepEqual(sumUsage([]), { total: 0, in: 0, out: 0, split: false });
});

test("the number sits under the last answer of a question and is the sum of all its rounds", () => {
  const items = buildItems(
    [
      user(1, "What pipelines exist?"),
      round(2, "Let me look.", split(100, 10), [call]),
      tool(3, "[]"),
      round(4, "There are none yet.", split(150, 20)),
    ],
    "done",
  );
  assert.deepEqual(items.map((i) => i.type), ["user", "assistant", "tool", "assistant"]);
  assert.deepEqual(usageOf(items), [null, null, null, { total: 280, in: 250, out: 30, split: true }]);
});

test("each question has its own number, and there is none for all of them together", () => {
  const items = buildItems(
    [user(1, "one"), round(2, "first", split(1000, 234)), user(3, "two"), round(4, "second", split(2000, 345)), user(5, "three"), round(6, "third")],
    "done",
  );
  assert.deepEqual(usageOf(items).filter(Boolean).map((u) => u.total), [1234, 2345]);
  assert.equal(items.filter((i) => i.usage).length, 2);
});

test("an older answer that has only a total shows the total without a split; one with no data shows nothing", () => {
  const items = buildItems([user(1, "old"), round(2, "answer", { tokens: 456 }), user(3, "older"), round(4, "nothing", { tokens: 0 })], "done");
  assert.deepEqual(usageOf(items), [null, { total: 456, in: 0, out: 0, split: false }, null, null]);
});

test("the confirmation of a start begins a new question of its own", () => {
  const items = buildItems(
    [user(1, "start it"), round(2, "Shall I?", split(100, 10)), user(3, model.CONFIRM_TEXT), round(4, "Started.", split(30, 5))],
    "done",
  );
  assert.deepEqual(usageOf(items).filter(Boolean).map((u) => u.total), [110, 35]);
});

test("while the question is still worked on no answer of it carries a number: the live number is the one that shows", () => {
  const messages = [user(1, "one"), round(2, "first", split(10, 1)), user(3, "two"), round(4, "thinking aloud", split(20, 2), [call])];
  const live = buildItems(messages, "running");
  assert.deepEqual(usageOf(live).filter(Boolean).map((u) => u.total), [11]);
  assert.equal(live.find((i) => i.text === "thinking aloud").usage, undefined);
  assert.deepEqual(usageOf(buildItems(messages, "done")).filter(Boolean).map((u) => u.total), [11, 22]);
});

test("an event of a finished round gives its number, an event that is not a finished round gives none", () => {
  assert.deepEqual(eventUsage({ turn: 2, state: "finished", tokens: 18, prompt_tokens: 11, completion_tokens: 7 }), { turn: 2, usage: { total: 18, in: 11, out: 7, split: true } });
  assert.deepEqual(eventUsage({ turn: 1, state: "finished", tokens: 40 }), { turn: 1, usage: { total: 40, in: 0, out: 0, split: false } });
  assert.equal(eventUsage({ turn: 1, state: "started" }), null);
  assert.equal(eventUsage({ turn: 1, state: "finished", error: true }), null);
  assert.equal(eventUsage({ state: "finished", tokens: 4 }), null);
  assert.equal(eventUsage(null), null);
});

test("the live number is the higher of what the events told and what the transcript holds since the last question", () => {
  const messages = [user(1, "old"), round(2, "old answer", split(900, 90)), user(3, "now"), round(4, "", split(100, 10), [call])];
  assert.equal(questionUsage(messages).total, 110, "only the rounds since the last question");
  const events = new Map([[1, { total: 110, in: 100, out: 10, split: true }]]);
  assert.equal(liveUsage(events, messages).total, 110);
  events.set(2, { total: 60, in: 50, out: 10, split: true });
  assert.equal(liveUsage(events, messages).total, 170, "the event of a round the transcript has not shown yet");
  assert.equal(liveUsage(new Map(), messages).total, 110, "a page that came late has only the transcript");
  assert.equal(liveUsage(new Map(), []).total, 0);
});

test("a missed event never makes the live number a partial sum: events that do not form an unbroken run from round 1 are not trusted", () => {
  const messages = [user(1, "now"), round(2, "", split(1000, 500), [call]), tool(3, "ok"), round(4, "", split(1200, 300), [call]), tool(5, "ok")];
  const usage = (inn, out) => ({ total: inn + out, in: inn, out, split: true });
  // the event of round 1 was lost: the events hold rounds 2 and 3 (3,400 in all), the transcript rounds 1 and 2 (3,000)
  const gap = new Map([[2, usage(1200, 300)], [3, usage(1500, 400)]]);
  assert.equal(liveUsage(gap, messages).total, 3000, "the transcript, not the partial sum of the events");
  // a page opened in the middle of the run holds the later rounds only
  assert.equal(liveUsage(new Map([[3, usage(1500, 400)]]), messages).total, 3000);
  // an unbroken run from round 1 is trusted, and a round that has no usage does not break it
  const whole = new Map([[1, usage(1000, 500)], [2, usage(1200, 300)], [3, usage(1500, 400)]]);
  assert.equal(liveUsage(whole, messages).total, 4900, "the round the transcript has not shown yet");
  assert.equal(liveUsage(new Map([[1, usage(1000, 500)], [2, usage(0, 0)], [3, usage(1500, 400)]]), messages).total, 3400);
  // a round missing at the end only costs the delay of the transcript
  assert.equal(liveUsage(new Map([[1, usage(1000, 500)]]), messages).total, 3000);
});

test("a number is written with the thousands separator of the language", () => {
  assert.equal(formatCount(1234567, "en"), "1,234,567");
  assert.equal(formatCount(1234567, "de"), "1.234.567");
  assert.equal(formatCount(456, "de"), "456");
  assert.equal(formatCount(1234, "not a language"), (1234).toLocaleString(), "an unknown language falls back to the default");
});
