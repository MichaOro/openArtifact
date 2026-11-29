/* The card labels (ADR-098) without the page: which labels a card carries and which of them show on the card (the chips themselves: `card-chips.js`), how the picker and the rule builder
 * offer them, and what the settings may do with a row. `labels` is what `GET /api/board/labels` answers:
 * `{labels: [{id, name, tone, position, show_on_card, artifact_count, rule_count, deletable}]}`; a card carries `labels: [{id, name, tone}]`. */

/** The labels a card carries, in the order the server gave. */
export function carried(task) {
  return task?.labels ?? [];
}

/** The ids of the labels a card carries. */
export function carriedIds(task) {
  return carried(task).map((l) => l.id);
}

/** The labels of a card the board draws: only those whose "Show on card" is on. Before the list of labels is known nothing is drawn (the
 * chips come when it is). */
export function visible(task, labels) {
  const on = new Set((labels?.labels ?? []).filter((l) => l.show_on_card).map((l) => l.id));
  return carried(task).filter((l) => on.has(l.id));
}

/** The labels as the choices of the picker: `{value: id, label: name, tone, checked}`. */
export function pickerItems(labels, ids) {
  const have = new Set(ids);
  return (labels?.labels ?? []).map((l) => ({ value: l.id, label: l.name, tone: l.tone, hex: l.hex, checked: have.has(l.id) }));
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
