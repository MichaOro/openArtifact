/* The client module of the Notes row action: `fill` draws the button of a row, `run` is what a press does. */
export default (ctx) => {
  const buttons = new Map();
  return {
    fill(button, execution) {
      buttons.set(execution.id, button);
      button.textContent = "N";
      button.title = ctx.t("notes.executions.action", { number: execution.number });
      button.setAttribute("aria-label", button.title);
    },
    run(execution) {
      buttons.get(execution.id).dataset.pressed = String(execution.number);
    },
  };
};
