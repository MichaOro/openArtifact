/* The card state (ADR-097) without the page: which value a card has, which one the board draws a chip for, how the rule builder offers
 * the values, and what the settings may do with a row. `states` is what `GET /api/board/states` answers:
 * `{title, states: [{id, name, tone, position, is_default, show_on_card, artifact_count, rule_count, deletable}]}`. */

/** The value a card has, or null (a card of an older answer, a value that is gone). */
export function stateOf(states, task) {
  return states?.states.find((s) => s.id === task?.state_id) ?? null;
}

/** The value the board draws a chip for: only one whose "Show on card" is on (every card has a value; the owner chooses which ones say something). */
export function chipState(states, task) {
  const state = stateOf(states, task);
  return state?.show_on_card ? state : null;
}

/** The default value (what a new card gets), or null before the list is known. */
export function defaultState(states) {
  return states?.states.find((s) => s.is_default) ?? null;
}

/** The values as the choices of a picker: `{value: id, label: name, tone, selected}`. */
export function stateChoices(states, currentId = null) {
  return (states?.states ?? []).map((s) => ({ value: s.id, label: s.name, tone: s.tone, hex: s.hex, selected: s.id === currentId }));
}

/** The values as options of the rule builder's choice field (`{value: id, label: name}`: rules point at the id, so a rename changes nothing). */
export function ruleOptions(states) {
  return (states?.states ?? []).map((s) => ({ value: s.id, label: s.name }));
}

/** The title the board gives the field ("Status" unless renamed); the fallback is used before the list is known. */
export function titleOf(states, fallback) {
  const title = states?.title?.trim();
  return title || fallback;
}

/** Why a row cannot be deleted now (the words are the settings' tooltip), or null when it can. `texts` has `default`, `used`. */
export function whyNotDeletable(state, texts) {
  if (state.deletable) return null;
  if (state.is_default) return texts.default;
  return texts.used(state.artifact_count, state.rule_count);
}

/** The order after moving the row at `from` one place (-1 up, +1 down), as the names the server takes; the same order if it cannot move. */
export function movedOrder(states, from, step) {
  const ids = states.map((s) => s.id);
  const to = from + step;
  if (to < 0 || to >= ids.length) return ids;
  const [item] = ids.splice(from, 1);
  ids.splice(to, 0, item);
  return ids;
}
