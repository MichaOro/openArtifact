/* The client module of a tab of the artifact dialog (ADR-131, addendum 29): the slot `openartifact.artifact-dialog.tabs` calls the default export once
 * when the page loads, with `ctx` = {dialog, t, request, key, uiApi}; it returns the function the dialog calls each time it shows a saved card, with
 * the card and the panel of the tab (`#artifact-panel-notes`, drawn by the part's template). */
export default function (ctx) {
  return (task, panel) => {
    const line = panel?.querySelector("[data-notes-line]");
    if (line) line.textContent = ctx.t("notes.dialog.card", { number: task.number });
  };
}
