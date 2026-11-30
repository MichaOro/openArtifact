/* The number icon of a card in a collapsed lane (card #213, ADR-115): a small card with its number, a button that opens the card. Every icon of
 * a list is equally big because the SIZE belongs to the list: `syncCardIcons` gives the list the shape (`--id-cols`, `--id-rows`) that
 * `card-id-model.js` made from the highest number, and the icons only draw their lines. The look is the catalog's `card-id-icon`
 * (forms.css). The list is kept, not made again: an icon that stays keeps its element (and the focus), one that moved is moved, one that is
 * gone is removed.
 *
 *   syncCardIcons(ul, [{id, number, title}], layoutOf(numbers));  // the click is the host's: it listens on the list
 */
import { t } from "../i18n.js";
import { idRows, plainText } from "./card-id-model.js";

function make(item) {
  const entry = document.createElement("li");
  entry.className = "card-id-icon__entry";
  entry.dataset.taskId = item.id;
  const button = document.createElement("button");
  button.type = "button";
  button.className = "card-id-icon";
  button.setAttribute("aria-haspopup", "dialog");
  entry.append(button);
  return entry;
}

function draw(entry, item, layout) {
  const button = entry.firstElementChild;
  const shape = `${item.number}/${layout.cols}x${layout.rows}`;
  if (button.dataset.shape !== shape) {
    button.dataset.shape = shape;
    button.replaceChildren(
      ...idRows(item.number, layout).map((line) => {
        const row = document.createElement("span");
        row.className = "card-id-icon__row";
        const mark = document.createElement("span");
        mark.className = "card-id-icon__mark";
        mark.textContent = line.mark;
        const digits = document.createElement("span");
        digits.className = "card-id-icon__digits";
        digits.textContent = line.digits;
        row.append(mark, digits);
        return row;
      }),
    );
  }
  const name = t("lane.card_icon", { number: plainText(item.number), title: item.title });
  button.title = `${plainText(item.number)} ${item.title}`;
  button.setAttribute("aria-label", name);
}

/**
 * Show the cards as icons in the list, in this order.
 * @param {HTMLElement} list the `<ul>` @param {{id: string, number: number, title: string}[]} items
 * @param {{cols: number, rows: number, multiline: boolean}} layout from `layoutOf`
 */
export function syncCardIcons(list, items, layout) {
  list.style.setProperty("--id-cols", String(layout.cols));
  list.style.setProperty("--id-rows", String(layout.rows));
  const have = new Map([...list.children].map((entry) => [entry.dataset.taskId, entry]));
  let at = list.firstElementChild;
  for (const item of items) {
    const entry = have.get(item.id) ?? make(item);
    have.delete(item.id);
    draw(entry, item, layout);
    if (entry === at) at = at.nextElementSibling;
    else list.insertBefore(entry, at);
  }
  for (const entry of have.values()) entry.remove();
}
