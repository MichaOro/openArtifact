/* What a management page (components/management-page.js, ADR-069) shows of the entries it holds, without the DOM.
 *
 * Two kinds of list use the frame:
 *   - a list filtered and ordered ON THE SERVER (the four management pages: agents, guards, pipelines, actions, ADR-176 addendum 2): the
 *     entries came already narrowed by the search, the tags and the status and in the chosen order; the page keeps that order and only
 *     splits them by its tabs (the actions for pipelines and the ones for guards);
 *   - a list filtered and ordered IN THE BROWSER (the archive of the board): the frame's own search and order do it here.
 *
 *   visibleEntries(items, config, {tab, search, sort})
 *   rememberedSort(sorts, window.location.search, stored)   // the order a server list starts with when the address names none
 *   const latest = latestOnly();  const answer = await latest(() => fetch(...));  if (answer.current) draw(answer.value);
 */

/** Whether an entry belongs to the open tab (a page without tabs, or without an open one, keeps every entry). */
export function inTab(item, tabs, tab) {
  if (!tab || !tabs?.length) return true;
  const found = tabs.find((x) => x.key === tab);
  return found ? Boolean(found.match(item)) : true;
}

/**
 * The entries the page shows, in their order (the whole list: pages are cut from it).
 * @param {object[]} items what the page holds
 * @param {{tabs?: {key: string, match: (item: object) => boolean}[], serverList?: boolean, matches?: (item: object, query: string) => boolean,
 *   search?: (item: object) => string, rank?: (item: object, query: string) => number, sorts?: {key: string, compare: (a: object, b: object) => number}[]}} config
 *   `serverList`: the server filtered and ordered the entries already (the order is kept, the search is not applied again)
 * @param {{tab?: string|null, search?: string, sort?: string}} state
 */
export function visibleEntries(items, config, { tab = null, search = "", sort = "" } = {}) {
  const shown = items.filter((item) => inTab(item, config.tabs, tab));
  if (config.serverList) return shown;
  const needle = String(search ?? "").trim().toLowerCase();
  const order = config.sorts?.find((s) => s.key === sort) ?? config.sorts?.[0];
  return shown
    .filter((item) => !needle || (config.matches ? config.matches(item, search) : (config.search?.(item) ?? "").toLowerCase().includes(needle)))
    .sort(order ? order.compare : () => 0)
    .sort((a, b) => (needle && config.rank ? config.rank(a, search) - config.rank(b, search) : 0)); // stable: the order above stays inside a rank
}

/**
 * A reader that keeps only the answer of the latest call: a list is loaded again at every change of its filter, and an answer that comes
 * after a newer request was sent must not draw the old list over the new one. An older call that fails is stale too (no error for it).
 * @returns {(read: () => Promise<any>) => Promise<{current: boolean, value?: any}>}
 */
export function latestOnly() {
  let turn = 0;
  return async (read) => {
    turn += 1;
    const mine = turn;
    try {
      const value = await read();
      return mine === turn ? { current: true, value } : { current: false };
    } catch (error) {
      if (mine !== turn) return { current: false };
      throw error;
    }
  };
}

/**
 * The remembered order of a list of the server (ADR-176 addendum 3): the order the page starts with when its address names none. The address
 * wins when it names an order (a link, the back button); an order the page no longer offers is forgotten.
 * @param {string[]} sorts the orders the page offers
 * @param {string} search the query string of the address
 * @param {string|null|undefined} stored the order the browser remembered for the page
 * @param {string} [name] the name of the order in the address (`archive.sort` for a list with a prefix, ADR-180)
 * @returns {string|null} the order to take, or null (the address's order, or the page's default)
 */
export function rememberedSort(sorts, search, stored, name = "sort") {
  if (new URLSearchParams(search).has(name)) return null;
  return stored && sorts.includes(stored) ? stored : null;
}
