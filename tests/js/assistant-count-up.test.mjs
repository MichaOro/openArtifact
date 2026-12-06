/* The count-up of the token number beside "Working" (assistant/count-up.js): small steps by the order of magnitude of the difference, a
 * short total time, an end exactly on the real value, never above it, and no movement when the system asks for none. */
import assert from "node:assert/strict";
import { test } from "node:test";

const { MAX_MS, createCounter, plan, stepFor, valueAt } = await import("../../openartifact/static/js/assistant/count-up.js");

test("the step follows the order of magnitude of the difference: ones up to 99, tens in the hundreds, hundreds in the thousands", () => {
  assert.deepEqual([1, 5, 9, 10, 99].map(stepFor), [1, 1, 1, 1, 1]);
  assert.deepEqual([100, 345, 999].map(stepFor), [10, 10, 10]);
  assert.deepEqual([1000, 4321, 9999].map(stepFor), [100, 100, 100]);
  assert.deepEqual([10000, 99999].map(stepFor), [1000, 1000]);
});

test("the total time is short for a small difference, never above the limit and closer to it the bigger the difference", () => {
  assert.ok(MAX_MS <= 800);
  const duration = (diff) => plan(0, diff, false).duration;
  assert.ok(duration(3) < duration(60));
  assert.ok(duration(60) <= duration(5000));
  for (const diff of [1, 9, 99, 345, 4321, 99999, 5_000_000]) assert.ok(duration(diff) <= MAX_MS, `${diff} takes ${duration(diff)} ms`);
  assert.equal(duration(99999), MAX_MS);
});

test("the shown value starts on the old number, rises step by step, ends exactly on the target and is never above it", () => {
  for (const [from, to] of [[0, 7], [0, 18], [23, 69], [120, 456], [1200, 5890], [0, 123456]]) {
    const { duration, step } = plan(from, to, false);
    assert.equal(valueAt(from, to, 0, false), from);
    let last = from;
    for (let at = 0; at <= duration + 50; at += 7) {
      const shown = valueAt(from, to, at, false);
      assert.ok(shown >= last, `${from}->${to} goes down at ${at}: ${last} -> ${shown}`);
      assert.ok(shown <= to, `${from}->${to} is ahead at ${at}: ${shown}`);
      if (shown !== last && shown !== to) assert.equal((shown - from) % step, 0, "the steps are whole steps until the last one");
      last = shown;
    }
    assert.equal(valueAt(from, to, duration, false), to);
    assert.equal(valueAt(from, to, duration + 1000, false), to);
  }
});

test("a hundreds-sized difference moves in tens, so the ones digit holds still until the end", () => {
  const seen = new Set();
  for (let at = 0; at < plan(1000, 1333, false).duration; at += 5) seen.add(valueAt(1000, 1333, at, false) % 10);
  assert.deepEqual([...seen], [0]);
});

test("a target that is not above the shown value, or no difference, is shown at once", () => {
  assert.equal(valueAt(50, 50, 0, false), 50);
  assert.equal(valueAt(50, 20, 0, false), 20);
  assert.equal(plan(50, 50, false).duration, 0);
});

test("with reduced motion the number jumps to the target and nothing is timed", () => {
  assert.equal(plan(0, 4321, true).duration, 0);
  assert.equal(valueAt(0, 4321, 0, true), 4321);
});

/** A counter on a clock of the test: `tick(ms)` runs the frames that are due, `shown` holds what the page would show. */
function rig({ reduced = false } = {}) {
  let time = 0;
  let queued = null;
  const shown = [];
  const counter = createCounter({
    show: (value) => shown.push(value),
    reduced: () => reduced,
    now: () => time,
    frame: (run) => {
      queued = run;
      return 1;
    },
    cancel: () => {
      queued = null;
    },
  });
  return {
    counter,
    shown,
    pending: () => queued !== null,
    tick(ms) {
      time += ms;
      const run = queued;
      queued = null;
      run?.(time);
    },
  };
}

test("the counter climbs from the shown value to each new target and stops on it", () => {
  const { counter, shown, tick, pending } = rig();
  counter.set(18);
  assert.equal(counter.value(), 0);
  for (let i = 0; i < 200 && pending(); i += 1) tick(16);
  assert.equal(counter.value(), 18);
  assert.equal(shown.at(-1), 18);
  assert.ok(shown.every((v, i) => i === 0 || v >= shown[i - 1]));
  assert.ok(shown.every((v) => v <= 18));
  assert.equal(pending(), false);
  counter.set(1018);
  for (let i = 0; i < 200 && pending(); i += 1) tick(16);
  assert.equal(counter.value(), 1018);
  assert.ok(shown.every((v) => v <= 1018));
});

test("a target that arrives while the number climbs carries on from the shown value, never from the old target", () => {
  const { counter, shown, tick } = rig();
  counter.set(500);
  tick(16);
  tick(100);
  const midway = counter.value();
  assert.ok(midway > 0 && midway < 500, `midway: ${midway}`);
  counter.set(900);
  assert.ok(counter.value() >= midway);
  for (let i = 0; i < 200; i += 1) tick(16);
  assert.equal(counter.value(), 900);
  assert.ok(shown.every((v, i) => i === 0 || v >= shown[i - 1]));
});

test("with reduced motion the counter shows the target at once and schedules nothing", () => {
  const { counter, shown, pending } = rig({ reduced: true });
  counter.set(777);
  assert.deepEqual(shown, [777]);
  assert.equal(pending(), false);
});

test("reset clears the number and drops what was climbing", () => {
  const { counter, shown, tick, pending } = rig();
  counter.set(300);
  tick(16);
  counter.reset();
  assert.equal(counter.value(), 0);
  assert.equal(shown.at(-1), 0);
  assert.equal(pending(), false);
});
