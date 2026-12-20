/* Entry point of the graph editor page: loads the node kinds, then the graph. */
import { AlertBar } from "../components/alert-bar.js";
import { registerScreenReader } from "../assistant/screen-registry.js";
import { GraphEditor } from "./editor.js";
import { editorScreen } from "./screen-reader.js";
import { loadAgentNames } from "./agent-inspector.js";
import { loadNodeTypes, setPlaceholders } from "./node-types.js";
import { request } from "../http.js";
import { t } from "../i18n.js";
import { loadEditorParts } from "./parts.js";
import { prefetchGraph } from "./api.js";
import { startEditor } from "./start-model.js";

const root = document.querySelector("[data-graph-id]");
// the entries of the "+" menu that are no kinds (a place held for something coming) come with the page
try {
  setPlaceholders(JSON.parse(root.dataset.menuPlaceholders ?? "[]"));
} catch {
  setPlaceholders([]);
}
// the names of the agents are for the cards of agent nodes: the editor works without them. The graph is asked for at once, with the kinds and the names
let editor = null;
startEditor({
  askGraph: () => prefetchGraph(root.dataset.kind, root.dataset.graphId),
  loadTypes: loadNodeTypes,
  loadNames: loadAgentNames,
  // the parts of the editor: the built-in ones and those other distributions add (ADR-131, addendum 26); a part of the toolbar or of the windows binds its element now
  loadParts: () => loadEditorParts({ t, request, root, kind: root.dataset.kind, id: root.dataset.graphId, graph: () => editor?.model.graph ?? null }),
  build: (parts) => {
    editor = new GraphEditor(root, parts);
    registerScreenReader(() => editorScreen(editor)); // what the assistant reads when it asks what is on the screen (card #289)
    return editor;
  },
})
  .catch(() => new AlertBar(root.querySelector("[data-alert]")).show(t("editor.editor_main.editor_could_not_be_loaded")))
  .finally(() => root.setAttribute("aria-busy", "false")); // drawn, or failed and said so
