/* The client module of the Notes block in the settings window of a node (slot `openartifact.editor.inspector-panels`): the editor calls `render` each time the
 * window is drawn for a node the part applies to, and puts the element it returns after the settings of the node. */
export default (ctx) => ({
  applies: (node) => node.kind !== "trigger",
  render(node) {
    const block = document.createElement("p");
    block.className = "ge-inspector__note";
    block.dataset.notesPanel = node.id;
    block.textContent = ctx.t("notes.editor.panel", { name: node.name });
    return block;
  },
});
