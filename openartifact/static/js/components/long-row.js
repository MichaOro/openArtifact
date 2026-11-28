/* The long row of a list: the row of the archive page (ADR-069 addendum 13), made available to every list that shows cards one under the other.
 * Two lines in a grid: the title at the left and the artifact number at the right on the first line, the lane (a quiet dot and its name) at the
 * left and a short note at the right (the day of archiving, the state of a run) under them. It is made of the parts of the card of a management
 * page (`cardBody`), so it looks the same wherever it stands: the archive page, the list of the archived children of a card, and the accordion of a
 * card in the Grouped board view (ADR-095). The whole row is one control (role button); an optional menu button (the shared action menu) is the only other control.
 *
 *   longRow({ title, number: 30, lane: "Backlog", laneHue: "2", note: "26.11.2026", onOpen: () => …,
 *             actions: [{ label: "Restore", icon: "undo", onSelect: () => … }], menuLabel: "Actions of #30" })
 *
 * What a click does is the caller's; the row only reports it. */
import { ActionMenu } from "./action-menu.js";
import { cardBody, chip, make } from "./management-page.js";
import { icon } from "./icons.js";

const menu = new ActionMenu();

/**
 * @param {object} options
 * @param {string} options.title the title, cut to one line with "…" (the whole title is its tooltip)
 * @param {number|string|null} [options.number] the artifact number, shown as "#number" at the right of the first line
 * @param {string|null} [options.lane] the name of the lane, with a dot in its colour
 * @param {string|null} [options.laneHue] the hue (1 to 8) of the lane's dot
 * @param {string|null} [options.laneTitle] the tooltip of the lane ("Archived from …")
 * @param {HTMLElement|string|null} [options.note] what stands at the right of the second line
 * @param {string|null} [options.label] the accessible name of the row (default: "#number title")
 * @param {boolean} [options.bordered] a permanent quiet outline (the accordion of a board card and the list window of the archived children)
 * @param {boolean} [options.muted] a row that is not a card but a way to more (the "+N archived" row of an accordion): quiet, dashed
 * @param {Record<string, string>} [options.data] data attributes of the button, for the page and the tests
 * @param {() => void} [options.onOpen]
 * @param {{label: string, icon: string, onSelect: () => void, disabledReason?: string}[]} [options.actions] the entries of the row's menu; none: no menu
 * @param {string} [options.menuLabel] the name of the menu button
 * @returns {HTMLLIElement}
 */
export function longRow({ title, number = null, lane = null, laneHue = null, laneTitle = null, note = null, label = null, muted = false, bordered = false, data = {}, onOpen = null, actions = [], menuLabel = "" }) {
  const item = make("li", `long-row glass${muted ? " long-row--muted" : ""}${bordered ? " long-row--bordered" : ""}`);
  // not a <button>: the parts of a card (heading, paragraphs, the foot) are not phrasing content, which a button may hold
  const open = make("div", "long-row__open");
  open.setAttribute("role", "button");
  open.tabIndex = 0;
  for (const [key, value] of Object.entries(data)) open.dataset[key] = value;
  const text = number == null ? title : `#${number} ${title}`;
  open.setAttribute("aria-label", label ?? text);
  if (onOpen) open.addEventListener("click", () => onOpen());
  open.addEventListener("keydown", (event) => {
    if (event.target !== open || (event.key !== "Enter" && event.key !== " ")) return;
    event.preventDefault();
    open.click(); // what a click does (here or in a handler higher up) is what the key does
  });
  const facts = [];
  if (lane) {
    const place = make("span", "long-row__lane", lane);
    if (laneHue) place.dataset.laneHue = laneHue;
    if (laneTitle) place.title = laneTitle;
    facts.push(place);
  }
  const body = cardBody({ title, chips: number == null ? [] : [chip(`#${number}`)], facts, date: note });
  body.querySelector(".mg-card__name").title = title;
  open.append(body);
  item.append(open);
  if (actions.length) {
    const more = make("button", "icon-button icon-button--sm long-row__menu");
    more.type = "button";
    more.setAttribute("aria-haspopup", "menu");
    more.setAttribute("aria-expanded", "false");
    more.title = menuLabel;
    more.setAttribute("aria-label", menuLabel);
    more.append(icon("more"));
    more.addEventListener("click", (event) => {
      event.stopPropagation();
      menu.toggle(more, actions, menuLabel);
    });
    item.append(more);
  }
  return item;
}
