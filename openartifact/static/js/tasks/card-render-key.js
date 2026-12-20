/* When a card on the board has to be drawn again (ADR-190 5.7).
 *
 * A resume of the board (`Board.load`) used to run the whole render of every card. A card is drawn again only when something its render reads has
 * changed: its WHOLE JSON, and the board-context stamp (what the render reads that is not in the card): the titles of the cards it refers to, its
 * run and its lock, the style of its lane, the lanes' meanings, the language, and whether the built-in marks run. `updated_at` is not the key: a
 * rule change, a state rename, a personal setting or a child move changes marks, chips or progress and leaves it as it was (the card sweeper keeps
 * it on purpose). Pure: no DOM, the board hands in the context. */
import { cardPreview, previewSegments } from "./body-model.js";
import { referenceNumbers } from "./references.js";

/** The numbers ("#12") a card's preview text refers to. */
export function referencedNumbers(task) {
  const segments = previewSegments(task);
  return referenceNumbers(segments ? segments.map((segment) => segment.text).join("") : cardPreview(task));
}

/**
 * The key of a card's render.
 * @param {object} task the card as the server sent it
 * @param {{titleOf: (number: number) => string|undefined, runOf: (id: string) => object|undefined, locked: (id: string) => boolean,
 *   laneStyle: (laneId: string) => string, lanes: string, language: string, marks: boolean}} context
 * @returns {string}
 */
export function renderKey(task, context) {
  const run = context.runOf(task.id);
  const stamp = [
    referencedNumbers(task).map((number) => [number, context.titleOf(number) ?? null]),
    run ? [run.stage_name ?? null, run.pipeline_name ?? null, run.status ?? null] : null,
    context.locked(task.id),
    context.laneStyle(task.lane_id),
    context.marks,
    context.lanes,
    context.language,
  ];
  return `${JSON.stringify(task)}\n${JSON.stringify(stamp)}`;
}

/** The key each card was last drawn with. A card with no key (never drawn through `draw`, or forgotten) is always drawn. */
export class CardRenderMemo {
  #keys = new Map();

  /**
   * Draw a card unless it was drawn with the same key.
   * @param {string} id
   * @param {string} key from `renderKey`
   * @param {() => void} draw
   * @returns {boolean} whether `draw` was called
   */
  render(id, key, draw) {
    if (this.#keys.get(id) === key) return false;
    draw();
    this.#keys.set(id, key);
    return true;
  }

  /** The card was drawn or changed another way: draw it the next time. */
  forget(id) {
    this.#keys.delete(id);
  }

  /** Something every card reads changed (the states, labels, parts, progress mode or lanes): draw all again the next time. */
  clear() {
    this.#keys.clear();
  }
}
