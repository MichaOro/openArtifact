/* The header of one lane (card #213, ADR-115): the title at the left and, anchored at the right, ONE flexible list of icons (components/icon-list.js,
 * the model of the status bar and the card icons): the card count, the mark of a sorted lane, Add, the collapse arrow and the lane's context menu.
 * Fixed order, only an active entry is drawn, no gap, the list grows to the left; what is hidden takes no room.
 *
 * What is drawn follows lane-header-model.js: the configured elements (the board's default and the lane's own choice, both from the settings). A
 * collapsed lane has only its expand arrow (whatever is configured) and the menu, so it can never get stuck. The context menu is always there. */
import { IconList } from "../components/icon-list.js";
import { defineVariant } from "../components/icon-list-model.js";
import { configured } from "./lane-header-model.js";

/** The entries of a lane's header: their fixed places, left to right. */
export const LANE_TOOLS = defineVariant({
  name: "lane header",
  allow: ["count", "sort", "add", "collapse", "menu"],
  order: { count: 10, sort: 20, add: 30, collapse: 40, menu: 60 },
  attrs: { key: "laneTool" },
});

const SELECTORS = {
  count: ".lane__count",
  sort: "[data-lane-sort]",
  add: "[data-create-task]",
  collapse: "[data-lane-collapse]",
  menu: "[data-lane-menu]",
};

export class LaneHeader {
  /** @param {HTMLElement} section the lane's `<section>` */
  constructor(section) {
    this.list = new IconList(section.querySelector("[data-lane-tools]"), LANE_TOOLS);
    for (const [key, selector] of Object.entries(SELECTORS)) this.list.add({ key, element: section.querySelector(selector), visible: false });
    this.state = { shown: { count: true, sort: true, add: true, collapse: true }, sorted: false, collapsed: false };
    this.draw();
  }

  /** Change what is known of the lane (`shown`, `sorted`, `collapsed`) and draw the header again. */
  update(changes) {
    Object.assign(this.state, changes);
    this.draw();
  }

  draw() {
    const keys = configured(this.state);
    for (const key of ["count", "sort", "add", "collapse"]) this.list.set(key, keys.includes(key));
    this.list.set("menu", true);
  }

  /** Whether an element is directly in the header now: what is not is offered by the lane's context menu. */
  isDirect(key) {
    return this.list.shown.includes(key);
  }
}
