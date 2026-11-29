/* The "Sorting" area of a lane's own settings (ADR-107, addendum): the order of THIS lane, the same editor as the Sorting area of the board's settings
 * (`sort-editor.js`) and the same saved set, so a change here shows in the board's settings and the other way round. It adds the lane's own words around
 * the editor: the lane takes the board's default (shown as a hint, with the rule in words), keeps the manual order, or has a rule of its own. */
import { t } from "../i18n.js";

const make = (tag, className = "", text = "") => Object.assign(document.createElement(tag), { className, textContent: text });

export class LaneSort {
  /**
   * @param {HTMLElement} root the element the area draws into
   * @param {import("./sort-editor.js").SortEditor} editor the shared editor
   */
  constructor(root, editor) {
    this.root = root;
    this.editor = editor;
    this.title = null;
    root.replaceChildren();
    editor.subscribe(() => this.#draw());
  }

  /** Show the order of the lane with this title (null: none; the area is empty). */
  show(title) {
    this.title = title;
    this.#draw();
  }

  /** The id of the lane in the saved set: the sort rules name a lane by its id, the dialog knows it by its title. */
  #lane() {
    const wanted = this.title?.toLowerCase();
    return this.editor.sort?.lanes.find((lane) => lane.name.toLowerCase() === wanted) ?? null;
  }

  #draw() {
    const lane = this.#lane();
    if (!lane) return this.root.replaceChildren();
    this.root.replaceChildren(make("p", "field__help", t("sort.intro_lane")), this.editor.element(lane.id));
  }
}
