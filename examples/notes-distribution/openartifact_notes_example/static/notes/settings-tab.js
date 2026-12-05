/* The client module of the Notes tab (ADR-131, addendum 20): the slot `openartifact.settings.tabs` of Settings > Personal runs it when
 * the page loads. `ctx` is the facade of the slot (`ctx.panel(key)` is the panel of a tab, `ctx.t` the translation), `config` is
 * what the part was contributed with. It fills one line of text. */
export default function (ctx, config) {
  const line = ctx.panel(ctx.key)?.querySelector("[data-notes-line]");
  if (line) line.textContent = ctx.t("notes.settings.line", { count: config.count });
}
