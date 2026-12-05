/* The client module of the Notes register of the flow's panel: drawn every time the panel is. */
export default (ctx) => ({
  render({ execution }) {
    const line = ctx.panel(ctx.key)?.querySelector("[data-notes-flow-line]");
    if (line) line.textContent = ctx.t("notes.flow.line", { number: execution.number });
  },
});
