/* The sort rules of the board (ADR-107), pure: which rule a lane has, how two cards compare under it, and the small edits of a rule the Sorting tab makes.
 *
 * A rule is an ordered list of criteria, each ascending or descending; a tie falls to the next criterion and finally to the card's position (what the
 * user gave by dragging), then its number. The rules are a view: the server keeps `position`. State and labels are compared by a custom order (the ids of
 * the values first to last; a value that is not in the list follows in the order of the settings); a card with several labels counts with the one that
 * comes first in that order, and a card without a label is last in both directions.
 *
 * Pinned cards (ADR-108) are not sorted: they stand first, in the order the server gives (the position), and the rule orders the others. */

export const CRITERIA = ["title", "number", "state", "labels", "updated", "created", "in_lane", "waiting", "running", "last_activity", "phase"];
const CUSTOM = new Set(["state", "labels", "phase"]);
/** What a lane can mean (ADR-109), in the order the criterion Phase ranks them by default: the values of its custom order. */
export const PHASES = ["backlog", "in_progress", "done"];
const PHASE_DEFINITIONS = PHASES.map((id) => ({ id }));
export const isCustom = (key) => CUSTOM.has(key);

/** The criteria that apply to a lane: its own rule, the board's default (while the lane takes it), or none (the positions).
 * @param {{mode: string, criteria?: object[]} | null | undefined} lane
 * @param {{mode: string, criteria?: object[]} | null | undefined} board
 * @returns {object[] | null} */
export function effectiveCriteria(lane, board) {
  const mode = lane?.mode ?? "default";
  if (mode === "rule") return lane.criteria?.length ? lane.criteria : null;
  if (mode === "default" && board?.mode === "rule") return board.criteria?.length ? board.criteria : null;
  return null;
}

/** The ids of the values in the order a criterion ranks them: the chosen order first, then the others in the order of the settings. */
export function rankedIds(order, definitions) {
  const known = definitions.map((d) => d.id);
  const chosen = (order ?? []).filter((id) => known.includes(id));
  return [...chosen, ...known.filter((id) => !chosen.includes(id))];
}

const time = (value) => {
  if (!value) return null;
  const ms = Date.parse(value);
  return Number.isNaN(ms) ? null : ms;
};

/** A comparable value of a card for a criterion: a number, a string, or null (no value: last in both directions). */
function valueOf(key, card, ranks, live) {
  switch (key) {
    case "title":
      return card.title ?? "";
    case "number":
      return card.number ?? null;
    case "state":
      return card.state_id ? (ranks.state.get(card.state_id) ?? ranks.state.size) : null;
    case "labels": {
      const mine = (card.labels ?? []).map((label) => ranks.labels.get(label.id)).filter((rank) => rank !== undefined);
      return mine.length ? Math.min(...mine) : null;
    }
    case "updated":
      return time(card.updated_at);
    case "created":
      return time(card.created_at);
    case "in_lane":
      return time(card.lane_since);
    case "waiting": // an open question to the user: ascending puts these cards first
      return (card.open_questions ?? 0) > 0 ? 0 : 1;
    case "running": // a run in progress right now (live, known to the page only): ascending puts these cards first
      return live(card) ? 0 : 1;
    case "last_activity":
      return time(card.last_activity);
    case "phase": // what the card's lane means (null: no phase, last in both directions)
      return card.phase ? (ranks.phase.get(card.phase) ?? ranks.phase.size) : null;
    default:
      return null;
  }
}

/** The comparison of two cards under these criteria.
 * @param {{key: string, direction?: string, order?: string[]}[]} criteria
 * @param {{states?: {id: string}[], labels?: {id: string}[], isRunning?: (card: object) => boolean}} definitions the values in the order of the settings,
 *   and whether a card has a run in progress now (that is live state of the page, not stored on the card)
 * @param {string} [locale] */
export function comparator(criteria, definitions = {}, locale = undefined) {
  const collator = new Intl.Collator(locale, { sensitivity: "base", numeric: true });
  const rank = (list) => new Map(list.map((id, index) => [id, index]));
  const chain = criteria.map((criterion) => {
    const ranks = {
      state: rank(rankedIds(criterion.key === "state" ? criterion.order : [], definitions.states ?? [])),
      labels: rank(rankedIds(criterion.key === "labels" ? criterion.order : [], definitions.labels ?? [])),
      phase: rank(rankedIds(criterion.key === "phase" ? criterion.order : [], PHASE_DEFINITIONS)),
    };
    return { key: criterion.key, sign: criterion.direction === "desc" ? -1 : 1, ranks };
  });
  const live = definitions.isRunning ?? (() => false);
  return (a, b) => {
    if (Boolean(a.pinned) !== Boolean(b.pinned)) return a.pinned ? -1 : 1; // pinned cards first, never sorted by the rule
    if (a.pinned) return byPosition(a, b);
    for (const { key, sign, ranks } of chain) {
      const x = valueOf(key, a, ranks, live);
      const y = valueOf(key, b, ranks, live);
      if (x === null && y === null) continue;
      if (x === null) return 1; // no value is last, whichever the direction
      if (y === null) return -1;
      const result = typeof x === "string" ? collator.compare(x, y) : x - y;
      if (result !== 0) return result * sign;
    }
    return byPosition(a, b);
  };
}

/** The position the user gave by dragging, then the number. */
function byPosition(a, b) {
  if (a.position !== b.position && a.position !== undefined && b.position !== undefined) return a.position < b.position ? -1 : 1;
  return (a.number ?? 0) - (b.number ?? 0);
}

/** The cards in the order the criteria give (a copy; the sort is stable). */
export const sortedBy = (cards, criteria, definitions, locale) => [...cards].sort(comparator(criteria, definitions, locale));

/** "Status, then Created (descending)": the rule as the lane's tooltip and the list in the tab say it.
 * @param {{key: string, direction?: string}[]} criteria
 * @param {{label: (key: string) => string, descending: string, then: string}} words */
export function describe(criteria, { label, descending, then }) {
  return criteria
    .map((c) => (c.direction === "desc" ? `${label(c.key)} (${descending})` : label(c.key)))
    .join(`, ${then} `);
}

// ── the edits of the Sorting tab ──────────────────────────────────────

/** The criteria that can still be added. */
export const available = (criteria) => CRITERIA.filter((key) => !criteria.some((c) => c.key === key));

/** A new criterion at the end: ascending, with an empty custom order for state and labels (the order of the settings). */
export const added = (criteria, key) => (criteria.some((c) => c.key === key) ? criteria : [...criteria, isCustom(key) ? { key, direction: "asc", order: [] } : { key, direction: "asc" }]);

export const removed = (criteria, key) => criteria.filter((c) => c.key !== key);

export const flipped = (criteria, key) => criteria.map((c) => (c.key === key ? { ...c, direction: c.direction === "desc" ? "asc" : "desc" } : c));

/** Move the entry at `from` to `to` (an index of the list as it is). */
export function moved(list, from, to) {
  if (from === to || from < 0 || to < 0 || from >= list.length || to >= list.length) return list;
  const next = [...list];
  const [entry] = next.splice(from, 1);
  next.splice(to, 0, entry);
  return next;
}

/** The criteria with the custom order of `key` replaced. */
export const withOrder = (criteria, key, order) => criteria.map((c) => (c.key === key ? { ...c, order } : c));

/** The custom order of a criterion as the whole list of ids the user sees (the chosen ones first, then the rest). */
export const fullOrder = (criterion, definitions) => rankedIds(criterion.order, definitions);

/** The body of a save: the whole set, as the server takes it (`lane` is the lane's id). */
export function saveBody(board, lanes) {
  return {
    default: { mode: board.mode === "rule" ? "rule" : "manual", criteria: board.criteria ?? [] },
    lanes: lanes.filter((lane) => lane.mode !== "default" || lane.criteria?.length).map((lane) => ({ lane: lane.id, mode: lane.mode, criteria: lane.criteria ?? [] })),
  };
}
