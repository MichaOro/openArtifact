/* The kinds of connection, as data (ADR-093). Every connection on the canvas is one `GraphEdge` drawn, selected, restyled, deleted and pasted by the
 * same code; a KIND differs only by what this table says: how its line is routed (`route`: a builder of geometry.js), whether it ends in an arrow, which
 * line styles it offers, whether its source hangs on its target (it is copied with it and does not take part in the levelling of ports), how the flow page
 * decorates it. A function that needs to know the kind asks `kindOfEdge` for this row and reads a PROPERTY; it never compares with a kind's name. Another
 * kind of connection (a later specialisation) is one more row here and one more route in geometry.js. No file outside this one writes the port names of the
 * tool attachment: `tests/test_edge_kinds.py` fails when one does. */

import { t } from "../i18n.js";

/** The port a tool leaves from (the top of the tool) and the port it arrives at (the bottom of its agent). */
export const ATTACHMENT_SOURCE_PORT = "tool";
export const ATTACHMENT_TARGET_PORT = "tools";

/** The input a loop node (For Each, later Repeat) is led back to at the end of its branch: the connection that arrives here is the kind `loop`. */
export const LOOP_TARGET_PORT = "next";

export const LINE_STYLES = ["curved", "straight", "elbow"];

export const EDGE_KINDS = {
  /** Output to input along the flow: an arrow at the end, the colour of the port it leaves from. */
  flow: {
    route: "forward",
    arrow: true,
    styles: LINE_STYLES,
    hangs: false,
    levelsPorts: true,
    flowDecoration: "order",
    cssName: (edge) => edge.source_port,
    label: null,
  },
  /** A tool hangs below its agent: dashed, no arrow, the same styles; it belongs to the agent (copied with it, not levelled with the stage ports). */
  attachment: {
    route: "hang",
    arrow: false,
    styles: LINE_STYLES,
    hangs: true,
    levelsPorts: false,
    flowDecoration: "tool",
    cssName: () => "attachment",
    label: null,
  },
  /** The end of a loop's branch leads back to the loop node's input "next": the line leaves to the right, runs below the nodes and comes up into the bottom
   * of the loop node (route "back"), with the arrow and the line styles of a flow edge. It is the one kind for every loop node (For Each, later Repeat); the flow
   * page shows how often it was gone along, the editor writes `label` on it. */
  loop: {
    route: "back",
    arrow: true,
    styles: LINE_STYLES,
    hangs: false,
    levelsPorts: false,
    flowDecoration: "count",
    cssName: () => "loop",
    label: t("editor.edge_kinds.repeats"),
  },
  /** A mapping: a reference in a field of a card shown as a line between two CARDS (the Mapping tab, ADR-152). It is no connection of the graph, so it is never in the editor's
   * edges and no pair of ports makes it (`kindNameOfPorts` never answers it): it leaves a side of the card the data comes from, ends in an arrow at the card that uses it,
   * is dotted, and has no line style to choose, nothing to select and nothing to delete; its label is the last segment of the reference. */
  mapping: {
    route: "cards",
    arrow: true,
    styles: [],
    hangs: false,
    levelsPorts: false,
    flowDecoration: null,
    cssName: () => "mapping",
    label: null,
  },
};

/** The name of the kind of connection a pair of ports makes. */
export function kindNameOfPorts(sourcePort, targetPort) {
  if (sourcePort === ATTACHMENT_SOURCE_PORT || targetPort === ATTACHMENT_TARGET_PORT) return "attachment";
  return targetPort === LOOP_TARGET_PORT ? "loop" : "flow";
}

/** The kind (a row of the table) of an edge. */
export function kindOfEdge(edge) {
  return EDGE_KINDS[kindNameOfPorts(edge.source_port, edge.target_port)];
}

/** The kind of a connection being dragged from `port` (either end of it). */
export function kindOfPort(port) {
  return EDGE_KINDS[kindNameOfPorts(port, port)];
}

/** The ends of a tool's attachment to an agent: the fields of a new edge. */
export function attachmentLink(toolId, agentId) {
  return { source_id: toolId, source_port: ATTACHMENT_SOURCE_PORT, target_id: agentId, target_port: ATTACHMENT_TARGET_PORT };
}

/** Is `port` the port a tool attaches to? (the connection rules ask this, not the name) */
export function isAttachmentTarget(port) {
  return port === ATTACHMENT_TARGET_PORT;
}
