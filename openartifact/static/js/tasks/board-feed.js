/* What reaches the board from the live stream: a burst of events becomes ONE change of the board per frame (ADR-190 5.8).
 *
 * `upsert(task)`, `remove(id)` and `reload()` are written into a FrameBatcher: per card only the last event of a frame is kept (a deleted card is a
 * tombstone), and a request to read the whole list again is kept once. The frame's flush gives `apply` the three together, so the board runs one
 * `#refresh()` (the arrangement of every card) for any number of events instead of one per event. Pure: no DOM, the board hands in `apply`. */
import { FrameBatcher, TOMBSTONE } from "../loading/frame-batcher.js";

const RELOAD = Symbol("reload");

export class BoardFeed {
  #batcher;

  /**
   * @param {(change: {upserts: object[], removes: string[], reload: boolean}) => void} apply the frame's change: cards to add or update, ids to
   *   drop and whether the list is to be read again (after the rest is applied)
   * @param {object} [options] the options of `FrameBatcher` (the browser's functions, replaceable in a test)
   */
  constructor(apply, options = {}) {
    this.#batcher = new FrameBatcher(
      (entries) => {
        const change = { upserts: [], removes: [], reload: false };
        for (const [key, value] of entries) {
          if (key === RELOAD) change.reload = true;
          else if (value === TOMBSTONE) change.removes.push(key);
          else change.upserts.push(value);
        }
        apply(change);
      },
      { ...options, onOverflow: () => this.reload() },
    );
  }

  upsert(task) {
    this.#batcher.push(task.id, task);
  }

  remove(id) {
    this.#batcher.remove(id);
  }

  /** The list is to be read again (asked for a hundred times in a frame, it is read once). */
  reload() {
    this.#batcher.push(RELOAD, true);
  }

  /** The newest data of a card the board writes itself (an answer of the server): an older event still waiting for the frame is dropped. */
  settle(id) {
    this.#batcher.drop(id);
  }

  /** An older event of this card waits: apply it first. */
  catchUp(id) {
    if (this.#batcher.has(id)) this.#batcher.flushNow();
  }

  /** The task of the newest event waiting for this card (`undefined` when none waits or the card waits to be removed); nothing is applied. */
  peek(id) {
    const waiting = this.#batcher.peek(id);
    return waiting === TOMBSTONE ? undefined : waiting;
  }

  /** The change of the waiting events is applied at once. */
  flushNow() {
    this.#batcher.flushNow();
  }

  /** Whether an event of this card waits for the frame. */
  has(id) {
    return this.#batcher.has(id);
  }

  pending() {
    return this.#batcher.pending();
  }
}
