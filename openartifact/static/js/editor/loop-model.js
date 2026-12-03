/* Which nodes of an action definition belong to the branch of a loop node, and which `${loop.NAME}` a node may read: the editor's MIRROR of
 * graph/loops.py (`body_of`, `LOOP_KINDS`), so the suggestions offer `${loop.item}` only where the check before publishing accepts it. The check of the
 * server has the last word (it reports `loop_outside`, `loop_no_branch`, `loop_no_next` ... in the window before a publish); this file only keeps the
 * editor from offering what that check would refuse. tests/test_loop_mirror.py and tests/js/loop-model.test.mjs read the same cases and hold both equal.
 * Pure functions over the plain nodes and edges of the editor (no DOM). */

/** The loop kinds, the output each leaves its branch by and the names of `${loop.NAME}` its branch may read. */
export const LOOPS = {
  for_each: { port: "each", names: ["item", "index", "count"] },
  repeat: { port: "round", names: ["round", "max_rounds"] },
};

/** The ids of the nodes reached from the connection at `port` of `loopId`, without going through `loopId` itself. */
export function bodyOf(edges, loopId, port) {
  const list = [...edges];
  const onward = new Map();
  for (const edge of list) onward.set(edge.source_id, [...(onward.get(edge.source_id) ?? []), edge.target_id]);
  const seen = new Set();
  const queue = list.filter((e) => e.source_id === loopId && e.source_port === port).map((e) => e.target_id);
  while (queue.length) {
    const id = queue.shift();
    if (seen.has(id) || id === loopId) continue;
    seen.add(id);
    queue.push(...(onward.get(id) ?? []));
  }
  return seen;
}

/** The branch of every loop node of the graph, by the id of the loop node (a Map of id to a Set of ids). */
export function bodies(nodes, edges) {
  const list = [...edges];
  return new Map([...nodes].filter((n) => n.kind in LOOPS).map((n) => [n.id, bodyOf(list, n.id, LOOPS[n.kind].port)]));
}

/** The names of `${loop.NAME}` that the node `nodeId` may read: those of every loop node whose branch holds it, and of the loop node itself (its
 * `collect` reads them); in the order of the table. */
export function loopNamesAt(nodes, edges, nodeId) {
  const list = [...nodes];
  const found = [];
  for (const [loopId, body] of bodies(list, edges)) {
    if (loopId !== nodeId && !body.has(nodeId)) continue;
    const kind = list.find((n) => n.id === loopId).kind;
    for (const name of LOOPS[kind].names) if (!found.includes(name)) found.push(name);
  }
  return found;
}
