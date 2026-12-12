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
 * filter has the same shape. */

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

/** The values of one filter, cleaned: trimmed, no empty ones, no repeats (ignoring case when `caseless`), only allowed ones, at most `max`
 * (and for a choice one), none longer than `maxLength`. */
function cleanValues(filter, raw) {
  const out = [];
  for (const item of [raw ?? []].flat()) {
    const value = tidy(item);
    if (!value) continue;
    if (filter.maxLength && [...value].length > filter.maxLength) continue;
    if (filter.values && !filter.values.includes(value)) continue;
    const same = filter.caseless ? (v) => fold(v) === fold(value) : (v) => v === value;
    if (out.some(same)) continue;
    out.push(value);
  }
  const limit = filter.kind === "choice" ? 1 : (filter.max ?? Infinity);
  return out.slice(0, limit);
}

/** A state with every part in its place: the search trimmed, each filter's values cleaned, an order the list has (else the default). */
export function normalize(config, { q = "", values = {}, sort = "" } = {}) {
  const sorts = config.sorts ?? [];
  return {
    q: String(q ?? "").trim(),
    values: Object.fromEntries((config.filters ?? []).map((filter) => [filter.key, cleanValues(filter, values[filter.key])])),
    sort: sorts.includes(sort) ? sort : (config.defaultSort ?? sorts[0] ?? ""),
  };
}

/** The state an address's query string holds (`?tag=a&tag=b&status=published&q=x&sort=changed`). */
export function fromSearch(config, search) {
  const p = new URLSearchParams(search ?? "");
  return normalize(config, {
    q: p.get("q") ?? "",
    values: Object.fromEntries((config.filters ?? []).map((filter) => [filter.key, p.getAll(filter.key)])),
    sort: p.get("sort") ?? "",
  });
}

/** The query string of the address for this state ("" when nothing is set). Parameters of the address that are not the list's (`current`)
 * stay as they were; the default order is not written, so the plain address is the plain list. */
export function toSearch(config, state, current = "") {
  const p = new URLSearchParams(current ?? "");
  for (const key of ["q", "sort", ...(config.filters ?? []).map((f) => f.key)]) p.delete(key);
  const clean = normalize(config, state);
  if (clean.q) p.set("q", clean.q);
  for (const filter of config.filters ?? []) for (const value of clean.values[filter.key]) p.append(filter.key, value);
  if (clean.sort && clean.sort !== config.defaultSort) p.set("sort", clean.sort);
  const text = p.toString();
  return text ? `?${text}` : "";
}

/** The query of the API call: the search, every value of every filter as its parameter (repeated for several) and the order, always. */
export function toQuery(config, state) {
  const clean = normalize(config, state);
  const p = new URLSearchParams();
  if (clean.q) p.set("q", clean.q);
  for (const filter of config.filters ?? []) for (const value of clean.values[filter.key]) p.append(filter.key, value);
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

/** The state with these values for one filter. */
export function withValues(config, state, key, values) {
  return normalize(config, { ...state, values: { ...state.values, [key]: values } });
}

/** The state after a value of a filter was ticked or unticked: a multi filter adds or removes it, a choice takes it or (when it was the one)
 * goes back to none. */
export function toggleValue(config, state, key, value) {
  const filter = (config.filters ?? []).find((f) => f.key === key);
  if (!filter) return normalize(config, state);
  const now = normalize(config, state).values[key];
  const same = filter.caseless ? (v) => fold(v) === fold(tidy(value)) : (v) => v === tidy(value);
  if (filter.kind === "choice") return withValues(config, state, key, now.some(same) ? [] : [value]);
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
