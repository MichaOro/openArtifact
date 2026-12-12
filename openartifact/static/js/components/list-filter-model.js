/* The filter and the order of a list as a value that lives in the page's address (ADR-176 addendum 1): the search, the filters and the order
 * a list bar shows (components/list-filter-bar.js), read from the address and written back to it, so that Back, Forward, a reload and a link keep
 * them, and the query the server filters and orders by. No DOM.
 *
 * The filters are DATA, not code: a list names its filters and its orders, and every rule below works for any of them.
 *
 *   config = {
 *     filters: [{key: "tag", kind: "multi", caseless: true, max: 20, maxLength: 32},       // several values, each a repeated parameter
 *               {key: "status", kind: "choice", values: ["published", "unpublished"]}],   // one value or none ("All")
 *     sorts: ["name", "name_desc", ...], defaultSort: "name",
 *   }
 *   state  = {q: "", values: {tag: ["GitHub"], status: []}, sort: "name"}
 *
 * `key` is the name of the parameter in the address and in the API's query (the management lists: `tag`, `status`, `q`, `sort`, ADR-176 2.6).
 * `values` (optional) are the values a filter allows; without them any value is kept (a tag: the server answers an empty list for a name
 * it has not got). `caseless`: two values that differ only in case are one (tags). A value of a choice is a list of none or one, so every
 * filter has the same shape.
 *
 * More kinds (the archive, card #586, ADR-180; any list may use them):
 *   {key: "pipeline", kind: "select"}                                        // one value of a long list (a select), like a choice
 *   {key: "stage", kind: "select", dependsOn: {key: "pipeline", except: ["none"]}}   // only with a value of `pipeline` (not "none");
 *                                                                            // a new pipeline takes the stage away
 *   {key: "period", kind: "period", presets: {"1d": 86400, "7d": 604800}, since: "archived_since", until: "archived_until"}
 *       // one value: a preset ("7d", the last seconds up to now when the list is loaded) or a range of days "2026-12-01..2026-12-10"
 *       // (either end may be left out); the API gets `since` and `until`, worked out when the query is made, so a link keeps "the last 7 days"
 *
 * `prefix` (config): the names in the ADDRESS start with it (`archive.q`, `archive.label`), for a list that shares its page's address with
 * another one (the archive and the board's search, which has `q`); the API's query has the plain names. */

/** The orders every management page has (ADR-176 2.6); a page adds its own (`used` of the guards, `nodes` of pipelines and actions). */
export const STANDARD_SORTS = Object.freeze(["name", "name_desc", "created", "created_asc", "changed", "changed_asc"]);

/** The filters of the four management pages (agents, guards, pipelines, actions): the tags (every one chosen, AND) and the status. */
export const MANAGEMENT_FILTERS = Object.freeze([
  Object.freeze({ key: "tag", kind: "multi", caseless: true, max: 20, maxLength: 32 }),
  Object.freeze({ key: "status", kind: "choice", values: Object.freeze(["published", "unpublished"]) }),
]);

/** The config of a management page's list: the standard filters and orders, the page's own orders after them, and the order it has without
 * a choice (`defaultSort`: what the page's list always had, so the address without `sort` is the page of before). */
export function managementConfig({ extraSorts = [], defaultSort = "name" } = {}) {
  return { filters: MANAGEMENT_FILTERS, sorts: [...STANDARD_SORTS, ...extraSorts], defaultSort };
}

const fold = (text) => String(text).toUpperCase().toLowerCase();
const tidy = (text) => String(text ?? "").split(/\s+/u).filter(Boolean).join(" ");

/** Whether a filter holds one value at most (every kind but `multi`). */
export const isSingle = (filter) => filter.kind !== "multi";

const DAY = /^\d{4}-\d{2}-\d{2}$/;
const validDay = (text) => DAY.test(text) && !Number.isNaN(new Date(`${text}T00:00:00`).getTime());

/** The two days of a range value of a period ("2026-12-01..2026-12-10", either end may be empty), or null when the value is no range. */
export function periodRange(value) {
  const parts = String(value ?? "").split("..");
  if (parts.length !== 2) return null;
  const [from, to] = parts;
  if (!from && !to) return null;
  if ((from && !validDay(from)) || (to && !validDay(to))) return null;
  if (from && to && from > to) return null;
  return { from, to };
}

/** The value of a range of days for a period ("" when neither end is given). */
export const rangeValue = (from, to) => (from || to ? `${from ?? ""}..${to ?? ""}` : "");

/** Whether a value fits a filter: a period takes one of its presets or a range of days; the others take their `values` (or anything). */
function allowed(filter, value) {
  if (filter.kind === "period") return Object.hasOwn(filter.presets ?? {}, value) || periodRange(value) !== null;
  return !filter.values || filter.values.includes(value);
}

/** The values of one filter, cleaned: trimmed, no empty ones, no repeats (ignoring case when `caseless`), only allowed ones, at most `max`
 * (and for a choice, a select and a period one), none longer than `maxLength`. */
function cleanValues(filter, raw) {
  const out = [];
  for (const item of [raw ?? []].flat()) {
    const value = tidy(item);
    if (!value) continue;
    if (filter.maxLength && [...value].length > filter.maxLength) continue;
    if (!allowed(filter, value)) continue;
    const same = filter.caseless ? (v) => fold(v) === fold(value) : (v) => v === value;
    if (out.some(same)) continue;
    out.push(value);
  }
  const limit = isSingle(filter) ? 1 : (filter.max ?? Infinity);
  return out.slice(0, limit);
}

/** Whether a filter that depends on another one (`dependsOn: {key, except}`) can hold a value: the other one has a value and not one of `except`. */
export function dependencyMet(config, values, filter) {
  const on = filter.dependsOn;
  if (!on) return true;
  const parent = values[on.key] ?? [];
  return parent.length > 0 && !parent.some((v) => (on.except ?? []).includes(v));
}

/** A state with every part in its place: the search trimmed, each filter's values cleaned (a dependent one only with its filter), an order
 * the list has (else the default). */
export function normalize(config, { q = "", values = {}, sort = "" } = {}) {
  const sorts = config.sorts ?? [];
  const cleaned = Object.fromEntries((config.filters ?? []).map((filter) => [filter.key, cleanValues(filter, values[filter.key])]));
  for (const filter of config.filters ?? []) if (!dependencyMet(config, cleaned, filter)) cleaned[filter.key] = [];
  return {
    q: String(q ?? "").trim(),
    values: cleaned,
    sort: sorts.includes(sort) ? sort : (config.defaultSort ?? sorts[0] ?? ""),
  };
}

/** The name of a part of the list in the address (`q`, `sort` or a filter's key), with the config's `prefix`. */
export const addressName = (config, key) => `${config.prefix ?? ""}${key}`;

/** The state an address's query string holds (`?tag=a&tag=b&status=published&q=x&sort=changed`). */
export function fromSearch(config, search) {
  const p = new URLSearchParams(search ?? "");
  const name = (key) => addressName(config, key);
  return normalize(config, {
    q: p.get(name("q")) ?? "",
    values: Object.fromEntries((config.filters ?? []).map((filter) => [filter.key, p.getAll(name(filter.key))])),
    sort: p.get(name("sort")) ?? "",
  });
}

/** The query string of the address for this state ("" when nothing is set). Parameters of the address that are not the list's (`current`)
 * stay as they were; the default order is not written, so the plain address is the plain list. */
export function toSearch(config, state, current = "") {
  const p = new URLSearchParams(current ?? "");
  const name = (key) => addressName(config, key);
  for (const key of ["q", "sort", ...(config.filters ?? []).map((f) => f.key)]) p.delete(name(key));
  const clean = normalize(config, state);
  if (clean.q) p.set(name("q"), clean.q);
  for (const filter of config.filters ?? []) for (const value of clean.values[filter.key]) p.append(name(filter.key), value);
  if (clean.sort && clean.sort !== config.defaultSort) p.set(name("sort"), clean.sort);
  const text = p.toString();
  return text ? `?${text}` : "";
}

/** The moments a period's value stands for at `now` (ms): `{since, until}` as ISO texts, either may be null. A preset is the last seconds up
 * to now; a range of days runs from the start of its first day to the end of its last, in the browser's time zone. */
export function periodBounds(filter, value, now = Date.now()) {
  const seconds = filter.presets?.[value];
  if (seconds !== undefined) return { since: new Date(now - seconds * 1000).toISOString(), until: null };
  const range = periodRange(value);
  if (!range) return { since: null, until: null };
  const since = range.from ? new Date(`${range.from}T00:00:00`).toISOString() : null;
  const until = range.to ? new Date(`${range.to}T23:59:59.999`).toISOString() : null;
  return { since, until };
}

/** The query of the API call: the search, every value of every filter as its parameter (repeated for several) and the order, always. A period
 * is its two moments (`since` and `until`, the names its filter gives), worked out at `now`. */
export function toQuery(config, state, now = Date.now()) {
  const clean = normalize(config, state);
  const p = new URLSearchParams();
  if (clean.q) p.set("q", clean.q);
  for (const filter of config.filters ?? []) {
    for (const value of clean.values[filter.key]) {
      if (filter.kind !== "period") {
        p.append(filter.key, value);
        continue;
      }
      const { since, until } = periodBounds(filter, value, now);
      if (since) p.set(filter.since ?? "since", since);
      if (until) p.set(filter.until ?? "until", until);
    }
  }
  if (clean.sort) p.set("sort", clean.sort);
  return p;
}

/** How many values are chosen in the filters (two tags and a status: 3); the number on the filter button. The search is not counted: it
 * is in sight. */
export function activeCount(config, state) {
  const clean = normalize(config, state);
  return (config.filters ?? []).reduce((sum, filter) => sum + clean.values[filter.key].length, 0);
}

/** Whether the list is narrowed at all (a filter or a search); the order is no narrowing. */
export function isActive(config, state) {
  return activeCount(config, state) > 0 || Boolean(normalize(config, state).q);
}

/** The state after "Reset": no search and no filter; the order stays (it narrows nothing). */
export function cleared(config, state) {
  return normalize(config, { sort: normalize(config, state).sort });
}

/** The state with these values for one filter. A filter that depends on it loses its value when the value changes (another pipeline: the
 * stage of the first one is no stage of it). */
export function withValues(config, state, key, values) {
  const before = normalize(config, state);
  const next = normalize(config, { ...state, values: { ...state.values, [key]: values } });
  if (next.values[key].join("\n") === before.values[key].join("\n")) return next;
  const dependents = (config.filters ?? []).filter((f) => f.dependsOn?.key === key).map((f) => f.key);
  if (!dependents.length) return next;
  return normalize(config, { ...next, values: { ...next.values, ...Object.fromEntries(dependents.map((k) => [k, []])) } });
}

/** The state after a value of a filter was ticked or unticked: a multi filter adds or removes it, a choice takes it or (when it was the one)
 * goes back to none. */
export function toggleValue(config, state, key, value) {
  const filter = (config.filters ?? []).find((f) => f.key === key);
  if (!filter) return normalize(config, state);
  const now = normalize(config, state).values[key];
  const same = filter.caseless ? (v) => fold(v) === fold(tidy(value)) : (v) => v === tidy(value);
  if (isSingle(filter)) return withValues(config, state, key, now.some(same) ? [] : [value]);
  return withValues(config, state, key, now.some(same) ? now.filter((v) => !same(v)) : [...now, value]);
}

/** The state after a click on a value in the list itself (a tag in a row, card #572 decision 5 and proposal 3): the filter is set to exactly
 * that value; a second click on the same value, while it is the only one, takes it off again. */
export function onlyValue(config, state, key, value) {
  const filter = (config.filters ?? []).find((f) => f.key === key);
  if (!filter) return normalize(config, state);
  const now = normalize(config, state).values[key];
  const same = filter.caseless ? (v) => fold(v) === fold(tidy(value)) : (v) => v === tidy(value);
  return withValues(config, state, key, now.length === 1 && same(now[0]) ? [] : [value]);
}

/** Whether a value is chosen in a filter (a row marks the tag the list is filtered by). */
export function isChosen(config, state, key, value) {
  const filter = (config.filters ?? []).find((f) => f.key === key);
  if (!filter) return false;
  const same = filter.caseless ? (v) => fold(v) === fold(tidy(value)) : (v) => v === tidy(value);
  return normalize(config, state).values[key].some(same);
}

/** Whether two states ask for the same list (the address would be the same). */
export function sameState(config, a, b) {
  return toSearch(config, a) === toSearch(config, b);
}
