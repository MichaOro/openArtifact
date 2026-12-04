/* The client module of the Notes column (ADR-131, addendum 21): the slot `openartifact.executions.columns` runs it when the page loads.
 * It returns what fills the cell of a row; `ctx.t` is the translation. */
export default (ctx) => ({
  fill(cell, execution) {
    cell.textContent = ctx.t("notes.executions.none", { number: execution.number });
  },
});
