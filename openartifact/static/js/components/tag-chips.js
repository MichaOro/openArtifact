/* The tags of an element in a row or a tile of an overview (ADR-176 addendum 1, card #572 decisions 4 and 5): the first tag as a chip and,
 * when there are more, a collector "+N" whose menu lists the others. A click on a tag, the chip or an entry of the menu, says "filter by this
 * tag" (`onTag(name)`); what that means is the page's (the list bar's `clickValue("tag", name)`: exactly this tag, a second click takes it
 * off). The tag the list is filtered by is drawn pressed.
 *
 *   row.append(tagChips(item.tags, {onTag: (name) => bar.clickValue("tag", name), active: bar.values("tag")}));
 *
 * Both are catalog chips (`chip-button chip-button--sm`, aria-pressed). The menu is ONE shared `ActionMenu` (fixed, in the body or the open
 * dialog), so a card that cuts what overflows it does not cut the menu, and a page with a thousand rows has one menu. A click and a double
 * click on a tag do not reach the row (no selection, no opening). Without `onTag` the tags only show: the first as a chip, the rest named in
 * the tooltip of "+N". */
import { ActionMenu } from "./action-menu.js";
import { sameTag, splitTags } from "./page-tags-model.js";
import { t } from "../i18n.js";

let menu = null;

const make = (tag, className = "", text = null) => {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== null) el.textContent = text;
  return el;
};

/** Keep a click and a double click on a tag away from the row around it. */
function own(button) {
  for (const type of ["click", "dblclick"]) button.addEventListener(type, (event) => event.stopPropagation());
  button.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " " || event.key === "Delete") event.stopPropagation(); // the row's Enter opens, Delete deletes
  });
}

/**
 * @param {string[]} names the element's tags, in its order
 * @param {{onTag?: (name: string) => void, active?: string[]}} [options] `active`: the tags the list is filtered by (drawn pressed)
 * @returns {HTMLElement} a `span.tag-chips` (empty when the element carries no tag)
 */
export function tagChips(names, { onTag = null, active = [] } = {}) {
  const box = make("span", "tag-chips");
  const { first, rest } = splitTags(names);
  if (!first) return box;
  const pressed = (name) => active.some((a) => sameTag(a, name));
  if (onTag) {
    const chip = make("button", "chip-button chip-button--sm tag-chips__tag", first);
    chip.type = "button";
    chip.dataset.tag = first;
    chip.title = t("components.tag_chips.filter_by", { name: first });
    chip.setAttribute("aria-pressed", String(pressed(first)));
    own(chip);
    chip.addEventListener("click", () => onTag(first));
    box.append(chip);
  } else {
    box.append(make("span", "ge-chip mg-chip tag-chips__tag", first));
  }
  if (!rest.length) return box;
  const label = t("components.tag_chips.more_label", { count: rest.length, names: rest.join(", ") });
  if (!onTag) {
    const more = make("span", "ge-chip mg-chip tag-chips__more", `+${rest.length}`);
    more.title = label;
    more.setAttribute("aria-label", label);
    box.append(more);
    return box;
  }
  const more = make("button", "chip-button chip-button--sm tag-chips__more", `+${rest.length}`);
  more.type = "button";
  more.dataset.moreTags = String(rest.length);
  more.title = label;
  more.setAttribute("aria-label", label);
  more.setAttribute("aria-haspopup", "menu");
  more.setAttribute("aria-expanded", "false"); // no pressed state on a menu button: its menu marks the tag the list is filtered by
  own(more);
  more.addEventListener("click", () => {
    menu ??= new ActionMenu();
    const items = rest.map((name) => ({ label: name, icon: pressed(name) ? "check" : "tag", onSelect: () => onTag(name) }));
    menu.toggle(more, items, t("components.tag_chips.menu_label"));
  });
  box.append(more);
  return box;
}
