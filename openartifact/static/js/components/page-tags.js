/* The pool of tags of a management page over the API (ADR-176 2.4) and ONE shared copy of it per page in the browser, so that the tag
 * choice of a window, the management of the tags and the filter bar of the list show the same tags: a change made in one is heard by the
 * others at once (`subscribe`). Every call answers the whole pool `{page, tags: [{id, name, used_by, created_at}], max_tags}`.
 *
 *   const pool = tagPool("agents");
 *   const off = pool.subscribe((answer) => ...);   await pool.load();   pool.current   // null until loaded
 *   await pool.create("GitHub");  await pool.rename(id, "GitHub Cloud");  await pool.remove(id, {confirm: true});
 *
 * No event of the server tells another tab about a change of a pool (ADR-176 addendum 1): a window loads the pool again when it opens. */
import { request } from "../http.js";

const base = (page) => `/api/tags/${encodeURIComponent(page)}`;
const one = (page, id) => `${base(page)}/${encodeURIComponent(id)}`;
const send = (url, method, body) => request(url, { method, body: body === undefined ? undefined : JSON.stringify(body) });

export const listTags = (page) => request(base(page));
export const createTag = (page, name) => send(base(page), "POST", { name });
/** A tag is named by its id here: a name may hold characters a path does not like. */
export const renameTag = (page, id, name) => send(one(page, id), "PATCH", { name });
/** Without `confirm` the server refuses while elements carry the tag (409 `tag_in_use` with `used_by`); with it the tag is taken off them. */
export const deleteTag = (page, id, confirm = false) => send(`${one(page, id)}${confirm ? "?confirm=true" : ""}`, "DELETE");

export class TagPool {
  constructor(page) {
    this.page = page;
    this.current = null;
    this.listeners = new Set();
    this.loading = null;
  }

  /** Hear every new state of the pool; returns the function that stops listening. */
  subscribe(listener) {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  /** Load the pool from the server (one request at a time); the listeners hear the answer. A failure rejects and keeps what was there. */
  load() {
    this.loading ??= listTags(this.page)
      .then((answer) => this.#take(answer))
      .finally(() => {
        this.loading = null;
      });
    return this.loading;
  }

  async create(name) {
    return this.#take(await createTag(this.page, name));
  }

  async rename(id, name) {
    return this.#take(await renameTag(this.page, id, name));
  }

  /** Answers the pool with `removed_from` (how many elements lost the tag). */
  async remove(id, { confirm = false } = {}) {
    return this.#take(await deleteTag(this.page, id, confirm));
  }

  #take(answer) {
    this.current = answer;
    for (const listener of this.listeners) listener(answer);
    return answer;
  }
}

const pools = new Map();

/** The one copy of a page's pool in this browser tab. */
export function tagPool(page) {
  if (!pools.has(page)) pools.set(page, new TagPool(page));
  return pools.get(page);
}
