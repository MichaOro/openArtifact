/* FrameBatcher: a burst of writes becomes one flush per frame (ADR-190 5.8).
 *
 * `push(key, value)` keeps only the last value per key; the first `push` of a frame schedules ONE flush, which hands the collected `Map` to the
 * callback. A key can be an object. A deletion is written as `TOMBSTONE`, so a card that is updated and then deleted within one frame is only
 * deleted, and one that is deleted and then written again is only written. While the tab is hidden the browser does not call animation-frame
 * callbacks, so the flush is then scheduled with a timer instead (and moved to the timer when the tab hides after the frame was asked for, by `visibilitychange`, so no further write is needed). Past `maxPending` keys the burst is dropped and
 * `onOverflow` is called. */

/** The value of a key whose entry was deleted. */
export const TOMBSTONE = Symbol("tombstone");

/** After this many ms a hidden tab flushes (animation frames do not run there). */
const HIDDEN_DELAY_MS = 250;
/** More keys than this in one frame are dropped and `onOverflow` is called: the burst never grows without bound, and the owner reads again. */
const MAX_PENDING = 500;

export class FrameBatcher {
  #pending = new Map();
  #timer = null; // { kind: "frame" | "timer", id }
  #unwatch = null; // stops listening for the tab to hide while a frame is waited for
  #flush;
  #env;
  #maxPending;
  #onOverflow;

  /**
   * @param {(entries: Map<unknown, unknown>) => void} flush called once per frame with what was set since the last flush
   * @param {object} [options] the browser's functions, replaceable in a test
   */
  constructor(flush, { frame, cancelFrame, after, cancelAfter, hidden, watch, hiddenDelay = HIDDEN_DELAY_MS, maxPending = MAX_PENDING, onOverflow = () => {} } = {}) {
    this.#flush = flush;
    this.#maxPending = maxPending;
    this.#onOverflow = onOverflow;
    this.#env = {
      frame: frame ?? ((callback) => globalThis.requestAnimationFrame(callback)),
      cancelFrame: cancelFrame ?? ((id) => globalThis.cancelAnimationFrame(id)),
      after: after ?? ((callback, ms) => globalThis.setTimeout(callback, ms)),
      cancelAfter: cancelAfter ?? ((id) => globalThis.clearTimeout(id)),
      hidden: hidden ?? (() => globalThis.document?.hidden === true),
      watch:
        watch ??
        ((callback) => {
          globalThis.document?.addEventListener?.("visibilitychange", callback);
          return () => globalThis.document?.removeEventListener?.("visibilitychange", callback);
        }),
      hiddenDelay,
    };
  }

  /** Write a value for a key (the last write of the frame wins). */
  push(key, value) {
    this.#pending.set(key, value);
    if (this.#pending.size > this.#maxPending) {
      this.stop(); // too much to be worth keeping: the owner reads everything again
      this.#onOverflow();
      return;
    }
    this.#schedule();
  }

  /** Write a deletion for a key. */
  remove(key) {
    this.push(key, TOMBSTONE);
  }

  /** Forget what is waiting for a key (a newer write has been made another way). */
  drop(key) {
    this.#pending.delete(key);
  }

  /** What waits for a key (`undefined` when nothing waits); a read, nothing is flushed. */
  peek(key) {
    return this.#pending.get(key);
  }

  has(key) {
    return this.#pending.has(key);
  }

  /** How many keys wait for the next flush. */
  pending() {
    return this.#pending.size;
  }

  /** Flush what is waiting now (the frame or timer that was asked for is cancelled). */
  flushNow() {
    this.#cancel();
    if (!this.#pending.size) return;
    const entries = this.#pending;
    this.#pending = new Map();
    this.#flush(entries);
  }

  /** Throw away what is waiting and the scheduled flush. */
  stop() {
    this.#cancel();
    this.#pending.clear();
  }

  #schedule() {
    const hidden = this.#env.hidden();
    if (this.#timer && !(hidden && this.#timer.kind === "frame")) return; // one flush is already on its way (a frame asked for in a tab that hid since moves to the timer)
    this.#cancel();
    const run = () => {
      this.#timer = null;
      this.flushNow();
    };
    if (hidden) {
      this.#timer = { kind: "timer", id: this.#env.after(run, this.#env.hiddenDelay) };
      return;
    }
    this.#timer = { kind: "frame", id: this.#env.frame(run) };
    // The tab can hide before the frame runs, and no further write may come: the flush must not wait for the tab to be shown again.
    this.#unwatch = this.#env.watch(() => {
      if (this.#timer?.kind === "frame" && this.#env.hidden() && this.#pending.size) this.#schedule();
    });
  }

  #cancel() {
    this.#unwatch?.();
    this.#unwatch = null;
    if (!this.#timer) return;
    if (this.#timer.kind === "frame") this.#env.cancelFrame(this.#timer.id);
    else this.#env.cancelAfter(this.#timer.id);
    this.#timer = null;
  }
}
