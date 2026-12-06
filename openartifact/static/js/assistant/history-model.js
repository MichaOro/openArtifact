/* The history of the assistant panel (card #274), pure: the conversations of `GET /api/assistant/sessions` as rows of a list, the merge of
 * a further page, the short relative time, the status marks and the rule which row may be deleted. No DOM, no request and no clock of its
 * own here (the caller gives `now`); `history.js` draws, a test calls these with plain data and a fixed time. */

/** How many conversations one page asks for (the route allows 1..200, the store keeps the newest 50). */
export const PAGE_SIZE = 20;

/** The marks of the five statuses of a session (assistant/store.py STATUSES): the words and icons are fixed, the tone is a token of the stylesheet. */
const MARKS = {
  running: { key: "running", icon: "play", tone: "active" },
  done: { key: "done", icon: "check", tone: "ok" },
  stopped: { key: "stopped", icon: "stop", tone: "muted" },
  failed: { key: "failed", icon: "x", tone: "danger" },
  limit: { key: "limit", icon: "flag", tone: "warning" },
};

/** The mark of a status; a status the page does not know is shown quietly (a newer server must not break the list). */
export function statusMark(status) {
  return MARKS[status] ?? { key: "unknown", icon: "clock", tone: "muted" };
}

/** Only a finished conversation can be deleted: the route answers 409 for a running one, so the page offers no button for it. */
export function canDelete(item) {
  return item?.status !== "running";
}

/** What "Clear history" removes of the conversations read: every finished one (a running one is never removed, so it is only named). */
export function clearable(items) {
  const finished = items.filter(canDelete);
  return { count: finished.length, keepsRunning: finished.length < items.length };
}

/** A zone-less text of the server is UTC (SQLite keeps no zone; `Date.parse` would take it as local time and be hours off). */
export function toMillis(value) {
  if (typeof value === "number") return value;
  const text = String(value ?? "").trim().replace(" ", "T");
  const zoned = /(Z|[+-]\d\d:?\d\d)$/i.test(text);
  const ms = Date.parse(zoned || !/T/.test(text) ? text : `${text}Z`);
  return Number.isNaN(ms) ? null : ms;
}
const time = toMillis;

/** The conversations newest first (by start, then by id so the order never flickers); the server sends them in that order already. */
export function newestFirst(items) {
  return [...items].sort((a, b) => (time(b.started_at) ?? 0) - (time(a.started_at) ?? 0) || (a.id < b.id ? 1 : a.id > b.id ? -1 : 0));
}

/**
 * Add a page to what is on screen. A conversation that is on screen already is replaced by the newer read (its status may have changed),
 * and one that moved into the page because a new conversation shifted the order is not listed twice.
 */
export function mergePage(current, page) {
  const known = new Map(current.map((item) => [item.id, item]));
  for (const item of page) known.set(item.id, item);
  return newestFirst([...known.values()]);
}

/** Whether a further page may exist: the last one came back full. A short page is the end. */
export function hasMore(page, limit = PAGE_SIZE) {
  return page.length >= limit;
}

/** Whether the list needs to be read again while it is open: a conversation of another tab or this one is still running. */
export function anyRunning(items) {
  return items.some((item) => item.status === "running");
}

/**
 * How long ago, as a count in a unit: `{ unit: "now" }` under a minute, then minutes, hours and days (up to a week; older shows only the date).
 * `now` is a millisecond clock given by the caller. A time in the future (a clock that differs from the server's) counts as now; one that
 * cannot be read gives null.
 */
export function relativeTime(started, now) {
  const then = time(started);
  if (then === null) return null;
  const seconds = Math.max(0, Math.floor((now - then) / 1000));
  if (seconds < 60) return { unit: "now", count: 0 };
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return { unit: "minutes", count: minutes };
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return { unit: "hours", count: hours };
  const days = Math.floor(hours / 24);
  if (days < 7) return { unit: "days", count: days };
  return null;
}

/** The title of a row: the cut first message the server made; an empty one gets the fallback. */
export function rowTitle(item, fallback) {
  const title = String(item?.title ?? "").trim();
  return title || fallback;
}
