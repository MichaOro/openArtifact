/* The tags of the management pages (ADR-176) without the page: the names as the server keeps them, the choice of an element's tags in a
 * window, the first tag and the "+N" of a row, and what the management of a page's tags may do with a row. No DOM.
 *
 * A page's pool is what `GET /api/tags/{page}` answers: `{page, tags: [{id, name, used_by, created_at}], max_tags}`; an element carries
 * `tags: ["name", ...]` (the pool's spelling, in the order they were given; the first is the one a row shows). */

/** The pages that have a pool of tags (the server's `Page`). */
export const PAGES = Object.freeze(["agents", "guards", "pipelines", "actions"]);
/** At most this many tags on one element, each a name of at most this many characters (names, not content: ADR-142 does not apply). */
export const MAX_TAGS = 20;
export const MAX_TAG_LENGTH = 32;

/** A name as the server keeps it: trimmed, every run of white space one space. */
export function tidyName(value) {
  return String(value ?? "")
    .split(/\s+/u)
    .filter(Boolean)
    .join(" ");
}

/** The form two names are compared in, ignoring case (upper then lower folds "ß" to "ss" as the server's `casefold` does). */
export function foldName(value) {
  return tidyName(value).toUpperCase().toLowerCase();
}

/** Whether two names are the same tag. */
export function sameTag(a, b) {
  return foldName(a) === foldName(b);
}

/** Whether the list holds this name (ignoring case). */
export function hasTag(names, name) {
  return (names ?? []).some((n) => sameTag(n, name));
}

/** The names after switching one on or off: off when the list holds it (in any case), else added at the end (the order is the order given). */
export function toggled(names, name) {
  return hasTag(names, name) ? names.filter((n) => !sameTag(n, name)) : [...names, tidyName(name)];
}

/** The tags of the pool whose name holds the text (ignoring case), in the pool's order; an empty text keeps them all. */
export function matching(tags, query) {
  const needle = foldName(query);
  return (tags ?? []).filter((tag) => !needle || foldName(tag.name).includes(needle));
}

/** The pool's tag of this name, or null. */
export function tagNamed(pool, name) {
  return (pool?.tags ?? []).find((tag) => sameTag(tag.name, name)) ?? null;
}

/**
 * The choice of a window, kept with the ids of the pool so that it follows a rename and a deletion made while the window is open:
 * `[{id, name}]`, `id` null for a name the pool has not got (yet). Built once from the element's names, then `followPool` after every
 * change of the pool.
 */
export function chosenEntries(names, pool) {
  return (names ?? []).map((name) => {
    const tag = tagNamed(pool, name);
    return tag ? { id: tag.id, name: tag.name } : { id: null, name: tidyName(name) };
  });
}

/** The choice after the pool changed: a renamed tag takes its new name, a deleted one leaves the choice (the user deleted it just now), a
 * name that was not in the pool and is there now gets its id; a name that is still not there stays, so the server says what is wrong. */
export function followPool(entries, pool) {
  const byId = new Map((pool?.tags ?? []).map((tag) => [tag.id, tag]));
  const out = [];
  for (const entry of entries ?? []) {
    if (entry.id !== null) {
      const tag = byId.get(entry.id);
      if (tag) out.push({ id: tag.id, name: tag.name });
      continue;
    }
    const tag = tagNamed(pool, entry.name);
    out.push(tag ? { id: tag.id, name: tag.name } : entry);
  }
  return out;
}

/** The tag names a filter holds after the pool changed from `before` to `after` (the filter keeps names, the address too): a renamed tag
 * takes its new name, a deleted one leaves; a name that was not in the pool before stays (the server answers an empty list for it). */
export function followRenames(names, before, after) {
  const now = new Map((after?.tags ?? []).map((tag) => [tag.id, tag.name]));
  return (names ?? []).flatMap((name) => {
    const old = tagNamed(before, name);
    if (!old) return [name];
    return now.has(old.id) ? [now.get(old.id)] : [];
  });
}

/** The checkable rows of the choice: every tag of the pool that holds the text, ticked when chosen; a chosen name the pool has not got comes
 * first, so it can be unticked. `[{value, label, checked, count}]`; `count` is how many elements carry it. */
export function choiceItems(pool, names, query = "") {
  const missing = (names ?? []).filter((name) => !tagNamed(pool, name) && (!foldName(query) || foldName(name).includes(foldName(query))));
  return [
    ...missing.map((name) => ({ value: name, label: name, checked: true, count: null })),
    ...matching(pool?.tags, query).map((tag) => ({ value: tag.name, label: tag.name, checked: hasTag(names, tag.name), count: tag.used_by })),
  ];
}

/** Whether one more tag can be chosen (an element carries at most MAX_TAGS). */
export function canAddMore(names) {
  return (names ?? []).length < MAX_TAGS;
}

/** What a row of an overview shows: the first tag and the rest behind the "+N" (`rest` empty: no collector). */
export function splitTags(names) {
  const list = names ?? [];
  return { first: list[0] ?? null, rest: list.slice(1) };
}

/** Why a name cannot be given to a new tag or a rename (`except`: the id of the tag being renamed, whose own name in another case is
 * allowed): "empty", "too_long", "taken" or null. The server says the same; this is for the message before the request. */
export function nameProblem(name, pool, { except = null } = {}) {
  const text = tidyName(name);
  if (!text) return "empty";
  if ([...text].length > MAX_TAG_LENGTH) return "too_long";
  const other = tagNamed(pool, text);
  if (other && other.id !== except) return "taken";
  return null;
}

/** What deleting a row of the management needs: "confirm" (elements carry it: ask first, naming the number) or "plain". */
export function deleteKind(tag) {
  return (tag?.used_by ?? 0) > 0 ? "confirm" : "plain";
}
