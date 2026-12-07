/* Watching a card, without the DOM (ADR-149): which types a person is told about, what the dialog shows first, whether it may be saved, and
 * the words of the rail's entry. The server owns the list of the types (`available`) and what is chosen when watching starts (`default`);
 * a watch that was read from it holds the types it was made with. tests/js/watch-model.test.mjs. */

/** What the rail's entry for a card says: pressed while the card is watched; the words are those of what a click opens.
 * @param {{watching?: boolean} | null | undefined} watch what the server answered (null: not known yet)
 * @returns {{pressed: boolean, key: "nav.watching" | "nav.watch"}} */
export function railView(watch) {
  const pressed = Boolean(watch?.watching);
  return { pressed, key: pressed ? "nav.watching" : "nav.watch" };
}

/** The types the dialog opens with: those of the watch, or, when the card is not watched yet, the preselected ones.
 * @param {{watching?: boolean, types?: string[], available?: string[], default?: string[]}} watch
 * @returns {Set<string>} */
export function initialTypes(watch) {
  const available = new Set(watch.available ?? []);
  const wanted = watch.watching ? (watch.types ?? []) : (watch.default ?? []);
  return new Set(wanted.filter((type) => available.has(type)));
}

/** The chosen types in the order the server lists them (what is sent).
 * @param {Iterable<string>} chosen @param {string[]} available */
export const orderedTypes = (chosen, available) => available.filter((type) => new Set(chosen).has(type));

/** A watch needs at least one type: with none the dialog cannot be saved (to stop, there is a button of its own). */
export const canSave = (chosen) => new Set(chosen).size > 0;

/** The key of the label of a type. */
export const labelKey = (type) => `watch.type.${type}`;
