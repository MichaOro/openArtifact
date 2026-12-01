/* The steps of an execution in groups, one per item of a For Each (card #238): the steps that ran for the same item follow each other (the For Each starts the
 * item, then the nodes of its branch), `item_index` (from 1) says which. Pure logic over the plain steps (no DOM), so the history draws and a test reads it. A
 * step outside a loop has no `item_index` and stands alone, before, between and after the groups. */

/** The preview an item carries in the step that starts it (`data.item_preview` of the For Each, at most 200 characters). */
const startOf = (steps) => steps.find((s) => s.port === "each" && Number.isInteger(s.data?.count) && s.data.index === s.item_index) ?? null;

/**
 * The steps cut into runs: `{index, steps}`, `index` null for steps outside a loop. Steps with the same `item_index` that follow each other are one group; the
 * item that comes round again (a For Each started a second time) is a group of its own.
 * @param {{item_index?: number|null}[]} steps in the order they ran
 */
export function groupByItem(steps) {
  const groups = [];
  for (const step of steps) {
    const index = Number.isInteger(step.item_index) ? step.item_index : null;
    const last = groups[groups.length - 1];
    if (index !== null && last && last.index === index) last.steps.push(step);
    else groups.push({ index, steps: [step] });
  }
  return groups;
}

/** What a group says of its item: `{index, count, preview, failed}` (`count` and `preview` null when the step that starts the item is not among the steps). */
export function describeGroup(group) {
  const start = startOf(group.steps);
  return {
    index: group.index,
    count: start?.data.count ?? null,
    preview: start?.data.item_preview || null,
    failed: group.steps.some((s) => s.outcome === "fail"),
  };
}
