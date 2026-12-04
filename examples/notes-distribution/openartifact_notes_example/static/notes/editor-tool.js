/* The client module of the Notes button in the toolbar of the graph editor (ADR-131, addendum 26): the slot `openartifact.editor.toolbar` calls the default
 * export once when the page loads. `ctx` is {t, request, root, bar, kind, id, graph(), key, uiApi}; the button is the element the template drew. */
export default (ctx) => {
  const button = ctx.bar.querySelector("[data-notes-tool]");
  button?.addEventListener("click", () => {
    ctx.root.dataset.notesTool = ctx.graph()?.name ?? ctx.id; // it only leaves a mark on the editor
  });
};
