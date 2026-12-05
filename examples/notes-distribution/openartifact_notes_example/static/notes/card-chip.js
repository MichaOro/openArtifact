/* The client module of a chip on the cards of the board (ADR-131, addendum 27): the slot `openartifact.board.card-parts` calls the default export
 * ONCE when the page loads, with `ctx` = {board, t, request, key, uiApi}; it returns the function the board calls for each card it draws (no import,
 * no request there: it must be cheap). The chip is `{text, tone?, title?}` and stands after the card's own chips; null draws nothing. */
export default function (ctx) {
  return (task) => (task.number % 5 === 0 ? { text: ctx.t("notes.board.chip"), tone: "blue", title: ctx.t("notes.board.chip_title", { number: task.number }) } : null);
}
