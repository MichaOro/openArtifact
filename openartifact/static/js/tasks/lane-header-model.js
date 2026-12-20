/* What the header of a lane shows and when it folds its elements into the popup (card #213, ADR-115). Pure.
 *
 * The elements the owner can configure are the card count, the mark of a sorted lane, Add and the collapse arrow. The lane's context menu is
 * always there. When the width does not suffice they do NOT drop one by one: all of them move together into ONE popup, opened by one small icon
 * (the fold icon); only the context menu stays outside. The title is cut with the ellipsis when it is short of room, but keeps at least its first
 * four characters: that minimum is reserved first, then the context menu, and the rest decides. */

/** The configurable elements, in the order they are drawn (left to right). */
export const ELEMENTS = ["count", "sort", "add", "collapse"];

/** How many characters of the title are never cut away. */
export const KEEP = 4;

/** The title as little as it may be drawn: its first four characters and the ellipsis (a title of four characters or fewer is whole). */
export function reservedTitle(title, keep = KEEP) {
  const chars = [...title];
  return chars.length <= keep ? title : `${chars.slice(0, keep).join("")}…`;
}

/**
 * What a lane shows of the configurable elements: the lane's own choice wins over the board's default; an element nobody turned off is shown.
 * @param {Partial<Record<string, boolean|null>>} [own] @param {Partial<Record<string, boolean>>} [fallback]
 */
export function resolve(own = {}, fallback = {}) {
  return Object.fromEntries(ELEMENTS.map((key) => [key, typeof own?.[key] === "boolean" ? own[key] : fallback?.[key] !== false]));
}

/**
 * The state of a header as the server drew it (templates/components/lane.html): the configured elements (`data-lane-shown`, a space-separated list;
 * `undefined` is every element, as in the empty lane template), whether a rule orders the lane and whether it is collapsed. The header starts from it,
 * so its first fit draws what the page already shows and the answers of the API (the same values) change nothing.
 * @param {string|undefined} listed @param {boolean} sorted @param {boolean} collapsed
 */
export function renderedState(listed, sorted, collapsed) {
  const names = listed === undefined ? ELEMENTS : listed.split(" ");
  return { shown: Object.fromEntries(ELEMENTS.map((key) => [key, names.includes(key)])), sorted, collapsed };
}

/**
 * The elements that exist in the header at all: the ones that are configured (the sort mark also needs a sorted lane). A collapsed lane has
 * its expand arrow and the card count, whatever is configured: it can never get stuck, and the strip always says how many cards the lane holds.
 * @param {{shown: Record<string, boolean>, sorted: boolean, collapsed: boolean}} state
 * @returns {string[]} keys in the order they are drawn
 */
export function configured({ shown, sorted, collapsed }) {
  if (collapsed) return ["count", "collapse"];
  return ELEMENTS.filter((key) => shown[key] && (key !== "sort" || sorted));
}

/**
 * How the header is drawn for the room it has: `inline` (every configured element is a button of its own), `fold` (all of them in the popup,
 * behind one icon) or `bare` (not even the fold icon fits beside the reserved title and the menu: the lane's context menu carries what the
 * header cannot).
 * @param {{available: number, title: number, elements: number[], fold: number, menu: number, gap: number}} widths pixels
 * @returns {"inline"|"fold"|"bare"}
 */
export function fitMode({ available, title, elements, fold, menu, gap }) {
  if (elements.length === 0) return "inline";
  const need = (parts) => parts.reduce((sum, part) => sum + part, 0) + gap * (parts.length - 1);
  if (need([title, ...elements, menu]) <= available) return "inline";
  return need([title, fold, menu]) <= available ? "fold" : "bare";
}

/**
 * The body that saves the whole set: the default, and every lane that decides something itself (a lane with no choice is left out, so it follows the
 * default). `changes` is applied to the board's default (`id` is `null`) or to the lane with this id (`null` in `changes` takes a lane's own choice back).
 * @param {{default: Record<string, boolean>, lanes: {id: string, name: string}[]}} config as the server answers
 * @param {string|null} id @param {Partial<Record<string, boolean|null>>} changes
 */
export function saveBody(config, id, changes) {
  const lanes = config.lanes
    .map((lane) => ({ lane: lane.id, ...Object.fromEntries(ELEMENTS.map((key) => [key, lane[key] ?? null])), ...(lane.id === id ? changes : {}) }))
    .filter((lane) => ELEMENTS.some((key) => typeof lane[key] === "boolean"))
    .map((lane) => Object.fromEntries(Object.entries(lane).filter(([key, value]) => key === "lane" || typeof value === "boolean")));
  return { default: Object.fromEntries(ELEMENTS.map((key) => [key, id === null && key in changes ? changes[key] : config.default[key]])), lanes };
}
