/* Entry point of the graph editor page: loads the node kinds, then the graph. */
import { AlertBar } from "../components/alert-bar.js";
import { registerScreenReader } from "../assistant/ui-context.js";
import { GraphEditor } from "./editor.js";
import { editorScreen } from "./screen-reader.js";
import { loadAgentNames } from "./agent-inspector.js";
import { loadNodeTypes, setPlaceholders } from "./node-types.js";
import { request } from "../http.js";
import { t } from "../i18n.js";
import { loadEditorParts } from "./parts.js";

const root = document.querySelector("[data-graph-id]");
// the entries of the "+" menu that are no kinds (a place held for something coming) come with the page
try {
  setPlaceholders(JSON.parse(root.dataset.menuPlaceholders ?? "[]"));
} catch {
  setPlaceholders([]);
}
// the names of the agents are for the cards of agent nodes: the editor works without them
Promise.all([loadNodeTypes(), loadAgentNames()])
  .then(async () => {
    let editor = null;
    // the parts of the editor: the built-in ones and those other distributions add (ADR-131, addendum 26); a part of the toolbar or of the windows binds its element now
    const parts = await loadEditorParts({ t, request, root, kind: root.dataset.kind, id: root.dataset.graphId, graph: () => editor?.model.graph ?? null });
    editor = new GraphEditor(root, parts);
    registerScreenReader(() => editorScreen(editor)); // what the assistant reads when it asks what is on the screen (card #289)
    return editor.load({ fit: true });
  })
  .catch(() => new AlertBar(root.querySelector("[data-alert]")).show(t("editor.editor_main.editor_could_not_be_loaded")));
