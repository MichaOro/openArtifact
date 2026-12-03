/* What the graph editor tells the assistant when it asks what is on the screen (card #289): the open pipeline or action and the selected node
 * with the texts of its settings (a script, a prompt, a configuration text). Only settings of the type text, lines and code are read, and
 * none that is named like a credential (assistant/ui-context-model.js). The values come from the node as the editor holds it. */
import { settingTexts } from "../assistant/ui-context-model.js";
import { typeOf } from "./node-types.js";

/** @param {{model: {graph: object|null}, selection: object|null, nodes: Map<string, object>}} editor */
export function editorScreen(editor) {
  const graph = editor.model.graph;
  if (!graph) return null;
  const screen = { subject: { kind: graph.kind === "action" ? "action" : "pipeline", id: graph.id, name: graph.name }, texts: [] };
  const node = editor.selection?.type === "node" ? editor.nodes.get(editor.selection.id) : null;
  if (node) {
    screen.node = { id: node.id, kind: node.kind, name: node.name };
    screen.texts = settingTexts(node, typeOf(node)?.settings);
  }
  return screen;
}
