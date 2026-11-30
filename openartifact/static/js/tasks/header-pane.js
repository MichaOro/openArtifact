/* The "Lane header" area of the settings (ADR-115): what the header of a lane shows. The board's settings hold the default (a compact select per element: Show or
 * Hide), a lane's own settings the override (shown, hidden, or "Board settings (shown|hidden)": the lane follows the default). It is the same pattern as
 * the sorting (`sort-pane.js`, ADR-107): one saved set, every change is sent at once and the answer is drawn again, so the board's settings and the lane's
 * settings show the same, and so does the `board.lane_header` event of another window. The context menu of a lane is not configurable. */
import { ELEMENTS, saveBody } from "./lane-header-model.js";
import { saveLaneHeader } from "./lane-header-api.js";
import { t } from "../i18n.js";

const make = (tag, className = "", text = "") => Object.assign(document.createElement(tag), { className, textContent: text });

export class HeaderPane {
  /**
   * @param {HTMLElement} root the element the pane draws into
   * @param {{onChanged?: (config: object) => void}} [hooks] called with the whole set after a change that was saved
   */
  constructor(root, { onChanged = () => {} } = {}) {
    this.root = root;
    this.onChanged = onChanged;
    this.config = null;
    this.scope = { kind: "board" };
    this.error = make("p", "form-error");
    this.error.setAttribute("role", "alert");
    this.error.hidden = true;
    root.replaceChildren();
  }

  /** Take the set the server answered with (or sent as an event) and draw it again. */
  load(config) {
    this.config = config;
    this.error.hidden = true;
    this.#draw();
  }

  /** Show the board's default (`{kind: "board"}`) or the choices of the lane with this title (`{kind: "lane", title}`). */
  show(scope) {
    this.scope = scope;
    this.#draw();
  }

  #lane() {
    const wanted = this.scope.title?.toLowerCase();
    return this.config?.lanes.find((lane) => lane.name.toLowerCase() === wanted) ?? null;
  }

  #draw() {
    if (!this.config) return;
    const lane = this.scope.kind === "lane" ? this.#lane() : null;
    if (this.scope.kind === "lane" && !lane) return this.root.replaceChildren();
    const grid = make("div", "lh-grid");
    for (const key of ELEMENTS) grid.append(this.#field(key, lane));
    this.root.replaceChildren(make("p", "field__help", t(lane ? "lane_header.intro_lane" : "lane_header.intro_board")), grid, this.error);
  }

  /** One element: a row with a label (left, one column) and a small select (right); the rows are stacked. The board's default says shown or hidden; a lane may also follow the default. */
  #field(key, lane) {
    const row = make("label", "lh-row");
    const name = make("span", "field__label", t(`lane_header.${key}`));
    const select = make("select", "field__control field__control--sm");
    select.dataset.headerElement = key;
    const current = lane ? lane[key] : this.config.default[key];
    const options = lane
      ? [
          ["", t(this.config.default[key] ? "lane_header.follow_shown" : "lane_header.follow_hidden")],
          ["true", t("lane_header.shown")],
          ["false", t("lane_header.hidden")],
        ]
      : [
          ["true", t("lane_header.shown")],
          ["false", t("lane_header.hidden")],
        ];
    for (const [value, text] of options) select.append(Object.assign(make("option", "", text), { value, selected: value === (current === null || current === undefined ? "" : String(current)) }));
    select.addEventListener("change", () => this.#save(lane?.id ?? null, { [key]: select.value === "" ? null : select.value === "true" }));
    row.append(name, select);
    return row;
  }

  async #save(id, changes) {
    try {
      const saved = await saveLaneHeader(saveBody(this.config, id, changes));
      this.load(saved);
      this.onChanged(saved);
    } catch (error) {
      this.error.textContent = error.message || t("lane_header.could_not_save");
      this.error.hidden = false;
      this.#draw(); // the select shows what is saved again
    }
  }
}
