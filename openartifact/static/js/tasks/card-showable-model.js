/* Which objects the card dialog may show. A card has an id, a lane and a title; an object that lacks one of them is no card (a partial record, the data of
 * an event) and an empty window for it would only hide what went wrong. An archived card has no lane any more (it keeps the lane it came from), so
 * for it the id and the title are what counts. Pure: no DOM. */

const filled = (value) => typeof value === "string" && value.trim() !== "";

/**
 * @param {unknown} card
 * @param {{archived?: boolean}} [options] `archived`: the card is looked at in the archive
 * @returns {boolean} whether the dialog may show it
 */
export function canShowCard(card, { archived = false } = {}) {
  if (!card || typeof card !== "object") return false;
  return filled(card.id) && filled(card.title) && (archived || filled(card.lane_id));
}
