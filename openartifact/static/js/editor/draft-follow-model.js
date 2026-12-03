/* What an open editor does when the event `definition.changed` names its own graph (card #255, ADR-126 addendum). No document access:
 * tests/js/draft-follow-model.test.mjs.
 *
 * Own changes are not announced: the editor's own writes go through `request` (http.js), which counts the writes in flight and the time
 * the last one ended. An event that arrives while a write is in flight, or within `OWN_WINDOW_MS` after the last one, is taken as the echo
 * of the editor's own change. (A foreign change inside that short window is not noticed; the next one is.) */
import { concerns } from "../changes/changes-model.js";

/** How long after its own write the editor counts an event as its own echo (ms). */
export const OWN_WINDOW_MS = 2000;

/**
 * Whether the event is one for this graph: a change of the pipeline or the action this editor shows.
 * @param {{object_type?: string, object_id?: string}} data
 * @param {"pipeline"|"action"} kind
 * @param {string} graphId
 */
export const isForGraph = (data, kind, graphId) => concerns(data, kind, graphId);

/**
 * Whether the editor made the change itself.
 * @param {{pending: number, last: number}} writes the writes of this page: in flight, and when the last one ended (ms)
 * @param {number} now ms
 */
export const isOwnChange = (writes, now) => writes.pending > 0 || now - writes.last < OWN_WINDOW_MS;

/**
 * What to do with a change event for this graph.
 * "ignore": the editor's own change; "reload": a foreign change and nothing is being edited, load it at once and say so briefly;
 * "ask": a foreign change while the user is in a window or drags, show the bar with Refresh.
 * @param {{own: boolean, busy: boolean}} state
 * @returns {"ignore"|"reload"|"ask"}
 */
export function decide({ own, busy }) {
  if (own) return "ignore";
  return busy ? "ask" : "reload";
}
