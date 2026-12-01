/* The steps of an execution in groups, one per item of a For Each (card #238) and one per round of a Repeat (card #239): the steps that ran for the same item
 * follow each other (the For Each starts the item, then the nodes of its branch), `item_index` (from 1) says which; the same for a round and `round`. Pure logic
 * over the plain steps (no DOM), so the history draws and a test reads it. A step outside a loop has neither and stands alone, before, between and after the
 * groups. The groups are not nested: a step that has both (a For Each inside a Repeat, or the other way round) belongs to the group of its item and says its
 * round in its chip; a step that has only a round (the Repeat's own steps) is in the group of its round, so the round is cut into pieces by the items. */

/** The step that starts a round: the Repeat's step at its output `round`, with the limit that counts (`data.max_rounds`). */
const roundStart = (steps, index) => steps.find((s) => s.port === "round" && Number.isInteger(s.data?.max_rounds) && s.data.round === index) ?? null;

/** The preview an item carries in the step that starts it (`data.item_preview` of the For Each, at most 200 characters). */
const startOf = (steps) => steps.find((s) => s.port === "each" && Number.isInteger(s.data?.count) && s.data.index === s.item_index) ?? null;

/**
 * The steps cut into runs: `{kind, index, steps}`, `kind` "item" or "round" (null and `index` null for steps outside a loop). Steps with the same `item_index`
 * (or, without one, the same `round`) that follow each other are one group; the item or the round that comes round again (a loop started a second time) is a
 * group of its own.
 * @param {{item_index?: number|null, round?: number|null}[]} steps in the order they ran
 */
export function groupByItem(steps) {
  const groups = [];
  for (const step of steps) {
    const item = Number.isInteger(step.item_index);
    const kind = item ? "item" : Number.isInteger(step.round) ? "round" : null;
    const index = item ? step.item_index : kind ? step.round : null;
    const last = groups[groups.length - 1];
    if (kind !== null && last && last.kind === kind && last.index === index) last.steps.push(step);
    else groups.push({ kind, index, steps: [step] });
  }
  return groups;
}

/** What a group says of its item or round: `{index, count, preview, failed}` (`count` is the number of items, or the most rounds; `count` and `preview` null
 * when the step that starts the item or round is not among the steps). */
export function describeGroup(group) {
  const start = group.kind === "round" ? roundStart(group.steps, group.index) : startOf(group.steps);
  return {
    index: group.index,
    count: (group.kind === "round" ? start?.data.max_rounds : start?.data.count) ?? null,
    preview: group.kind === "round" ? null : start?.data.item_preview || null,
    failed: group.steps.some((s) => s.outcome === "fail"),
  };
}
