/* The header of one lane (card #213, ADR-115): the title at the left and, anchored at the right, ONE flexible list of icons (components/icon-list.js,
 * the model of the status bar and the card icons): the card count, the mark of a sorted lane, Add, the collapse arrow, the fold icon and the lane's
 * context menu. Fixed order, only an active entry is drawn, no gap, the list grows to the left; what is hidden takes no room.
 *
 * What is drawn follows lane-header-model.js: the configured elements (the board's default and the lane's own choice, both from the settings) and the
 * room. Short of room, ALL configured elements go together into ONE popup behind the fold icon; only the context menu stays outside; the title keeps at
 * least its first four characters and the ellipsis (that minimum is reserved first, then the menu, then the rest decides). A collapsed lane has only
 * its card count, its expand arrow (whatever is configured) and the menu. The width is measured, never assumed: the header is fitted again whenever it is resized, a
 * title or a count changes. */
import { ActionMenu } from "../components/action-menu.js";
import { IconList } from "../components/icon-list.js";
import { defineVariant } from "../components/icon-list-model.js";
import { configured, fitMode, renderedState, reservedTitle } from "./lane-header-model.js";
import { fitNow, requestFit } from "./lane-header-fit.js";
import { t, tn } from "../i18n.js";

/** The entries of a lane's header: their fixed places, left to right. */
export const LANE_TOOLS = defineVariant({
  name: "lane header",
  allow: ["count", "sort", "add", "collapse", "fold", "menu"],
  order: { count: 10, sort: 20, add: 30, collapse: 40, fold: 50, menu: 60 },
  attrs: { key: "laneTool" },
});

const SELECTORS = {
  count: ".lane__count",
  sort: "[data-lane-sort]",
  add: "[data-create-task]",
  collapse: "[data-lane-collapse]",
  fold: "[data-lane-fold]",
  menu: "[data-lane-menu]",
};

let popup = null; // one menu serves every lane's fold icon

const px = (value) => Number.parseFloat(value) || 0;
let canvas = null;

/** The header of each observed element, and the one observer of all: the headers that were resized in one frame are fitted together. */
const owners = new WeakMap();
let observer = null;
function resizes() {
  if (typeof ResizeObserver !== "function") return null;
  observer ??= new ResizeObserver((entries) => fitNow(entries.map((entry) => owners.get(entry.target)).filter(Boolean)));
  return observer;
}

export class LaneHeader {
  /** @param {HTMLElement} section the lane's `<section>` */
  constructor(section) {
    this.section = section;
    this.header = section.querySelector(".lane__header");
    this.title = section.querySelector(".lane__title");
    this.name = section.querySelector("[data-lane-name]");
    this.tools = section.querySelector("[data-lane-tools]");
    this.list = new IconList(this.tools, LANE_TOOLS);
    for (const [key, selector] of Object.entries(SELECTORS)) this.list.add({ key, element: section.querySelector(selector), visible: false });
    this.state = renderedState(section.dataset.laneShown, section.hasAttribute("data-lane-sorted"), section.classList.contains("lane--collapsed")); // as the server drew it
    /** `inline`, `fold` or `bare` (see `fitMode`). */
    this.mode = "inline";
    this.countText = "";
    this.list.element("fold").addEventListener("click", () => this.#openFold());
    if (resizes()) {
      owners.set(this.header, this);
      resizes().observe(this.header);
    }
    this.fit();
  }

  /** Change what is known of the lane (`shown`, `sorted`, `collapsed`) and draw the header again. */
  update(changes) {
    Object.assign(this.state, changes);
    this.fit();
  }

  /** The number on the badge changed (its width does): fit again only then. */
  setCount(text) {
    if (text === this.countText) return;
    this.countText = text;
    this.fit();
  }

  /** Whether the header offers an element now, directly or in the popup: the lane's context menu offers what the header does not (switched off, or
   * no room even for the popup). */
  offers(key) {
    return this.list.shown.includes(key) || (this.mode === "fold" && configured(this.state).includes(key));
  }

  /** Draw the header for the room it has now: in the next frame, together with the other headers that asked (`lane-header-fit.js`). */
  fit() {
    requestFit(this);
  }

  /** Draw the header with every configured element inline (the room is measured with everything drawn). Writes only. */
  prepare() {
    this.#draw("inline");
  }

  /** What the header needs to choose its mode (null: nothing to fit, a folded lane or one that is not in the page). Reads only. */
  measure() {
    if (this.state.collapsed || !this.header.isConnected || !this.header.clientWidth) return null;
    const style = getComputedStyle(this.header);
    const gap = px(getComputedStyle(this.tools).columnGap);
    const widths = {
      available: this.header.clientWidth - px(style.paddingLeft) - px(style.paddingRight),
      title: this.#reservedWidth(),
      elements: configured(this.state).map((key) => this.list.element(key).offsetWidth),
      menu: this.list.element("menu").offsetWidth,
      gap,
    };
    widths.fold = widths.menu; // the fold icon is the same component as the menu's
    return widths;
  }

  /** Draw the header for the room `measure` found. Writes only. */
  apply(widths) {
    const mode = fitMode(widths);
    if (mode !== "inline") this.#draw(mode);
  }

  #draw(mode) {
    const keys = configured(this.state);
    this.mode = mode;
    for (const key of ["count", "sort", "add", "collapse"]) this.list.set(key, mode === "inline" && keys.includes(key));
    this.list.set("fold", mode === "fold" && keys.length > 0);
    this.list.set("menu", true);
    this.header.dataset.laneHeader = mode;
  }

  /** The width the title needs at the least: its first four characters, the ellipsis and the coloured dot before it. */
  #reservedWidth() {
    canvas ??= document.createElement("canvas").getContext("2d");
    const style = getComputedStyle(this.name);
    canvas.font = `${style.fontStyle} ${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
    let text = reservedTitle(this.name.textContent.trim());
    if (style.textTransform === "uppercase") text = text.toUpperCase();
    const spacing = px(style.letterSpacing);
    const dot = px(getComputedStyle(this.title, "::before").width) + px(getComputedStyle(this.title).columnGap);
    return Math.ceil(canvas.measureText(text).width + spacing * [...text].length + dot) + 3; // + 3 px: the canvas and the page round a little differently
  }

  #openFold() {
    popup ??= new ActionMenu();
    const click = (key) => () => this.list.element(key).click(); // the one place that does it: the element's own handler
    const keys = configured(this.state);
    const items = [];
    if (keys.includes("count")) items.push({ label: tn("count.artifact", Number(this.countText.split("/")[0]) || 0), icon: "card", onSelect: () => {} });
    if (keys.includes("sort")) items.push({ label: this.list.element("sort").title, icon: "sort", onSelect: click("sort") });
    if (keys.includes("add")) items.push({ label: t("lane.add_artifact"), icon: "plus", onSelect: click("add") });
    if (keys.includes("collapse")) items.push({ label: t("lane.collapse"), icon: "chevrons-left", onSelect: click("collapse") });
    popup.toggle(this.list.element("fold"), items, t("lane.fold_title", { title: this.name.textContent.trim() }));
  }
}
