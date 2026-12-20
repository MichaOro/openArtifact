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

/** The keys a form draws: its widgets read the page's context (defaults, most, first number of a switch) by them. */
export function fieldKeys(manifest) {
  return new Set(manifest.sections.flatMap((section) => section.fields).map((field) => field.key));
}

/** Whether a new context changes what the form of these keys draws: only the entries of its own keys count, so a form that reads none of
 * the storage status is not drawn again when one arrives, and nor is one when the status says what it said before. */
export function contextChanged(before, after, keys) {
  const part = (context) => JSON.stringify(["defaults", "maxima", "on_values"].map((name) => [...keys].map((key) => context?.[name]?.[key] ?? null)));
  return part(before) !== part(after);
}

/** Whether a form may be drawn now. It may not while a typed number waits for its pause (its value is so far only in the field) or a
 * save of this page is queued behind the answer being drawn (`waiting`). What arrives unasked (an event, a re-read after a reconnect, a
 * storage status) also waits while a save is on its way (its answer is the newer truth) and while the person is in the form
 * (`focusInside`: the window has the focus and the focus is, or is going, inside the form). The answer to the person's own action is
 * drawn under them, unless a number waits. */
export function mayDraw({ waiting, saving, unasked, focusInside }) {
  if (waiting) return false;
  return !(unasked && (saving || focusInside));
}
