/* What Settings > Personal decides without the DOM (card #444): which keys may be emptied, and whether an emptied value is sent. */

/** The keys that may be emptied: a field without a default. The manifest API leaves a null default out (exclude_none), so "no
 * default" is `undefined` here as well as `null`. */
export function clearableKeys(manifest) {
  return new Set(manifest.sections.flatMap((section) => section.fields).filter((field) => field.default == null).map((field) => field.key));
}

/** An emptied value (`null`) is sent only for a clearable key: a field with a default is not cleared, the last number stays. */
export function isSendable(key, value, clearable) {
  return !(value === null && !clearable.has(key));
}
