/* The client module of a column on the list of agents (ADR-131, addendum 25): the slot `openartifact.lists.columns` calls the default export
 * once when the page loads, with `ctx` = {t, request, list, reload}; it returns the function that gives the text of one entry, which is
 * added to the line of facts of its card or row. */
export default function (ctx) {
  return (agent) => ctx.t("notes.agents.column", { name: agent.name });
}
