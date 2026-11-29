/* The pinned cards of a lane (ADR-108), pure: they are the first block of the lane, above every unpinned card, whatever the lane's order. What a drag may
 * do follows from that, and this module is the one place that says it:
 *
 *  - an unpinned card never lands inside the pinned block: it lands directly below the last pinned card, and while it is dragged over the pinned
 *    block no gap opens there (the placeholder shows from the first unpinned place downwards);
 *  - a pinned card is placed only inside the pinned block: dragged over the unpinned part of its own lane the drop is refused (it goes back); dragged
 *    into another lane it joins that lane's pinned block, never the unpinned cards;
 *  - in a lane that is sorted by a rule, an unpinned card dragged inside it is refused (ADR-107) and one dragged into it stands where the rule puts
 *    it; the pinned block is ordered by the user in every lane. */

/** How the rail's pin entry and the dialog's header show a card (ADR-114): pressed while the card is pinned; the words are those of the action it offers.
 * @param {{pinned?: boolean} | null | undefined} task the card shown (null: one that is being created)
 * @returns {{pressed: boolean, key: "nav.pin" | "nav.unpin"}} */
export function pinView(task) {
  const pressed = Boolean(task?.pinned);
  return { pressed, key: pressed ? "nav.unpin" : "nav.pin" };
}

/** How many cards of the list are pinned (the pinned block is first, so this is also where the unpinned part begins).
 * @param {({pinned?: boolean} | null)[]} items */
export const pinnedCount = (items) => items.filter((item) => item?.pinned).length;

/**
 * Where a dragged card goes.
 * @param {object} options
 * @param {({pinned?: boolean} | null)[]} options.items the cards of the target lane in order, without the dragged one
 * @param {{pinned?: boolean}} options.dragged
 * @param {number} options.wanted the index the pointer asks for: the dragged card would stand before `items[wanted]` (`items.length`: the end)
 * @param {boolean} options.sameLane the card is dragged inside the lane it comes from
 * @param {boolean} options.sorted the target lane is sorted by a rule
 * @returns {{refuse: true, reason: "sorted" | "pinned"} | {byRule: true} | {index: number}}
 *   `refuse`: the card goes back; `byRule`: the lane's rule decides where it stands; `index`: it stands before `items[index]`
 */
export function dropPlan({ items, dragged, wanted, sameLane, sorted }) {
  const pins = pinnedCount(items);
  if (dragged.pinned) {
    if (sameLane && wanted > pins) return { refuse: true, reason: "pinned" };
    return { index: Math.min(wanted, pins) };
  }
  if (sorted) return sameLane ? { refuse: true, reason: "sorted" } : { byRule: true };
  return { index: Math.max(wanted, pins) };
}

/** The sort key a card gets when it is moved into a lane without a place of its own: a pinned card at the end of the pinned block, an unpinned one at
 * the top of the unpinned part. `lane`: the lane's cards (without the moved one) with their positions.
 * @param {{pinned?: boolean, position: number}[]} lane @param {boolean} pinned */
export function landingPosition(lane, pinned) {
  const same = lane.filter((card) => Boolean(card.pinned) === Boolean(pinned));
  if (!same.length) return 0;
  const positions = same.map((card) => card.position);
  return pinned ? Math.max(...positions) + 1 : Math.min(...positions) - 1;
}

/** The sort key of a card that stands between two neighbours; a neighbour of the other block does not count (positions are only compared inside a block).
 * @param {{pinned?: boolean, position: number} | null} prev @param {{pinned?: boolean, position: number} | null} next @param {boolean} pinned */
export function positionBetween(prev, next, pinned) {
  const p = prev && Boolean(prev.pinned) === Boolean(pinned) ? prev : null;
  const n = next && Boolean(next.pinned) === Boolean(pinned) ? next : null;
  if (p && n) return (p.position + n.position) / 2;
  if (n) return n.position - 1;
  if (p) return p.position + 1;
  return 0;
}
