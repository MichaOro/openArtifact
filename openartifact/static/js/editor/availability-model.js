/* Whether the value of a node is there for the node that reads it, without a DOM: the mapping explorer says it beside each value when it is opened at a
 * node (the reader). It is read from the connections of the graph alone; nothing here resolves a value and nothing changes what a reference is.
 *
 * The rule, for a reader R and another node S (the lines that lead back to a loop's `next` input are not ways in front of a node, as in
 * graph/preflight.py `check_branch_order`):
 *
 *   - `available`   S is in front of R on every way from the trigger: removing S from the graph cuts R off from the trigger.
 *   - `conditional` S is in front of R on some way only (behind one branch of an If or a Switch, behind an error line, on a way round a cycle), or S is in
 *                   the branch of a loop that R lies behind but not in (the loop may have run for no item).
 *   - `later`       S is not in front of R: it comes after R, or lies in a branch R is not in; it has not run when R reads.
 *   - `unknown`     the graph does not decide it: S is not reached from the trigger, or R is not (an unfinished graph).
 *
 * `null` (no judgement, nothing is shown) when there is no reader, the reader is not in the graph, or the graph has stages: the way from stage to stage of a
 * pipeline is not told by these lines alone. */
import { LOOP_TARGET_PORT } from "./edge-kinds.js";
import { LOOPS, bodyOf } from "./loop-model.js";

export const AVAILABLE = "available";
export const CONDITIONAL = "conditional";
export const LATER = "later";
export const UNKNOWN = "unknown";

/** The port of a loop node that the branch comes back to: a line into it is not a way in front of the nodes of the branch. */
const BACK_PORT = LOOP_TARGET_PORT;

/** The ids reached from `starts` along `onward`, never entering `skip`. */
function walk(starts, onward, skip = null) {
  const seen = new Set();
  const queue = starts.filter((id) => id !== skip);
  while (queue.length) {
    const id = queue.shift();
    if (seen.has(id) || id === skip) continue;
    seen.add(id);
    queue.push(...(onward.get(id) ?? []));
  }
  return seen;
}

function adjacency(edges, from, to) {
  const map = new Map();
  for (const edge of edges) map.set(edge[from], [...(map.get(edge[from]) ?? []), edge[to]]);
  return map;
}

/**
 * The state of every other node of the graph for the node `readerId` (a Map of node id to `available`, `conditional`, `later` or `unknown`), or null when nothing is judged.
 * @param {Iterable<{id: string, kind: string}>} nodes
 * @param {Iterable<{source_id: string, source_port: string, target_id: string, target_port: string}>} edges
 * @param {string|null} readerId
 */
export function availabilityAt(nodes, edges, readerId) {
  const list = [...nodes];
  const all = [...edges];
  if (!readerId || !list.some((n) => n.id === readerId) || list.some((n) => n.kind === "stage")) return null;
  const forward = all.filter((e) => e.target_port !== BACK_PORT);
  const onward = adjacency(forward, "source_id", "target_id");
  const entries = list.filter((n) => n.kind === "trigger").map((n) => n.id);
  const reached = walk(entries, onward);
  const found = new Map();
  const others = list.filter((n) => n.id !== readerId);
  if (!reached.has(readerId)) {
    for (const node of others) found.set(node.id, UNKNOWN);
    return found;
  }
  const before = walk([readerId], adjacency(forward, "target_id", "source_id")); // the ancestors of the reader; it is in it only when a cycle leads back to it
  before.delete(readerId);
  const bodiesOf = new Map(list.filter((n) => n.kind in LOOPS).map((n) => [n.id, bodyOf(all, n.id, LOOPS[n.kind].port)]));
  for (const node of others) {
    if (!reached.has(node.id)) found.set(node.id, UNKNOWN);
    else if (before.has(node.id)) found.set(node.id, walk(entries, onward, node.id).has(readerId) ? CONDITIONAL : AVAILABLE);
    else {
      const behindLoop = [...bodiesOf].some(([loopId, body]) => body.has(node.id) && !body.has(readerId) && before.has(loopId));
      found.set(node.id, behindLoop ? CONDITIONAL : LATER);
    }
  }
  return found;
}
