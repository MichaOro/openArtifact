/* The card labels (ADR-098) without the page: which labels a card carries, how many chips the board draws, how the picker and the rule builder
 * offer them, and what the settings may do with a row. `labels` is what `GET /api/board/labels` answers:
 * `{labels: [{id, name, tone, position, artifact_count, rule_count, deletable}]}`; a card carries `labels: [{id, name, tone}]`. */

/** How many label chips a board card draws before it says "+k". */
export const MAX_CHIPS = 3;

/** The labels a card carries, in the order the server gave. */
export function carried(task) {
  return task?.labels ?? [];
}

/** The ids of the labels a card carries. */
export function carriedIds(task) {
  return carried(task).map((l) => l.id);
}

/** The chips of a board card: the first `max` labels and how many more there are. */
export function chips(task, max = MAX_CHIPS) {
  const all = carried(task);
  return { shown: all.slice(0, max), more: Math.max(all.length - max, 0) };
}

/** The labels as the choices of the picker: `{value: id, label: name, tone, checked}`. */
export function pickerItems(labels, ids) {
  const have = new Set(ids);
  return (labels?.labels ?? []).map((l) => ({ value: l.id, label: l.name, tone: l.tone, checked: have.has(l.id) }));
}

/** The ids after switching one label on or off (the order of the label list is the server's: the set is what counts). */
export function toggled(ids, id) {
  return ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id];
}

/** The value of the rail's field: the names, or null when the card carries none (the page says "None"). */
export function railValue(task) {
  const names = carried(task).map((l) => l.name);
  return names.length ? names.join(", ") : null;
}

/** The labels as options of the rule builder's choice field (`{value: id, label: name}`: rules point at the id, so a rename changes nothing). */
export function ruleOptions(labels) {
  return (labels?.labels ?? []).map((l) => ({ value: l.id, label: l.name }));
}

/** What deleting a row needs: "rules" (refused: a rule asks for it), "confirm" (cards carry it: ask first, naming the number) or "plain". */
export function deleteKind(label) {
  if (label.rule_count > 0) return "rules";
  return label.artifact_count > 0 ? "confirm" : "plain";
}

/** Why a row cannot be deleted at all (the words are the settings' tooltip), or null. `texts.used(rules)`. */
export function whyNotDeletable(label, texts) {
  return deleteKind(label) === "rules" ? texts.used(label.rule_count) : null;
}

/** The order after moving the row at `from` one place (-1 up, +1 down), as the ids the server takes; the same order if it cannot move. */
export function movedOrder(labels, from, step) {
  const ids = labels.map((l) => l.id);
  const to = from + step;
  if (to < 0 || to >= ids.length) return ids;
  const [item] = ids.splice(from, 1);
  ids.splice(to, 0, item);
  return ids;
}
