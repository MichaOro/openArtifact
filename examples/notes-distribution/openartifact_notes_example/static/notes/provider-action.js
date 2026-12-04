/* The client module of an action in the row of a provider (ADR-131, addendum 23): the slot `openartifact.providers.row-actions` calls the
 * default export once when the page loads; it returns the function that makes the button of one row. `ctx` is {t, icon, tool, act,
 * reload, request, banner}: `tool(text, glyph, onClick)` is the button the built-in actions use. */
export default function (ctx) {
  return (provider) => ctx.tool(ctx.t("notes.provider.action"), null, () => ctx.banner.show(ctx.t("notes.provider.shown", { name: provider.name }), { autoHide: 4000 }));
}
