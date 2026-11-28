/* The "Sorting" area of the board's settings (ADR-107): how the cards of a lane are ordered. Left the board's default and the lanes, each with its mode
 * (Board default, Manual order, Own rule); right the editor of the one that is chosen. The editor itself is the shared `sort-editor.js` (the lane's own
 * settings use the same one): this pane only lists the rules and says which one is open. Every change is sent at once and the answer is drawn again: the
 * dialog's Save belongs to the rules and is not needed here, like the Status and Labels areas. */
import { BOARD } from "./sort-editor.js";
import { t } from "../i18n.js";

const make = (tag, className = "", text = "") => Object.assign(document.createElement(tag), { className, textContent: text });

export class SortPane {
  /**
   * @param {HTMLElement} root the element the pane draws into
   * @param {import("./sort-editor.js").SortEditor} editor the shared editor; the pane draws again whenever its set changes
   */
  constructor(root, editor) {
    this.root = root;
    this.editor = editor;
    this.selected = BOARD;
    root.replaceChildren();
    editor.subscribe(() => this.#draw());
  }

  #draw() {
    const sort = this.editor.sort;
    if (!sort) return;
    if (this.selected !== BOARD && !sort.lanes.some((lane) => lane.id === this.selected)) this.selected = BOARD;
    const list = make("ul", "so-list");
    list.append(this.#item(BOARD, t("sort.board_default"), this.editor.modeText(sort.default, { board: true })));
    for (const lane of sort.lanes) list.append(this.#item(lane.id, lane.name, this.editor.modeText(lane)));
    const layout = make("div", "so-layout");
    const rule = this.editor.rule(this.selected);
    layout.append(list, this.editor.element(this.selected, { heading: this.selected === BOARD ? t("sort.board_default") : rule.name }));
    this.root.replaceChildren(make("p", "field__help", t("sort.intro")), layout);
  }

  #item(id, name, mode) {
    const item = make("li", "so-item");
    const button = make("button", "so-item__button");
    button.type = "button";
    button.dataset.sortItem = id;
    button.setAttribute("aria-pressed", String(id === this.selected));
    button.append(make("span", "so-item__name", name), make("span", "so-item__mode", mode));
    button.addEventListener("click", () => {
      this.selected = id;
      this.#draw();
    });
    item.append(button);
    return item;
  }
}
