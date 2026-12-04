/* The client module of an item in the board's options menu (ADR-131, addendum 27): the slot `openartifact.board.menu` calls the default export once
 * when the page loads, with `ctx` = {board, t, request, key, uiApi}; it returns the function the board calls each time the menu opens. The item is
 * `{label, icon?, onSelect()}` (an array of them or null are fine too) and stands in the order of the slot. */
export default function (ctx) {
  return () => ({ label: ctx.t("notes.board.menu"), icon: "tag", onSelect: () => ctx.board.announce(ctx.t("notes.board.menu_done")) });
}
