/* The mark of the broken references of a node in the Mapping tab (ADR-162): a badge on the card of the node that HOLDS them, because a reference whose node is gone has no line to carry a mark.
 * It is a button with an icon of its own shape and the number in digits, so it is told from everything else by more than its colour; pressed, it shows the references in the details panel
 * (mapping-details.js) with why each is broken and what to do. Only the Mapping tab has it. */
import { icon } from "../components/icons.js";
import { tn } from "../i18n.js";

/**
 * Put the badge on a card, change it, or take it off.
 * @param {HTMLElement} card the element of the node
 * @param {{count: number, name: string, open: boolean, controls?: string, onToggle: () => void}} state `count` how many references of the node are broken (none: the badge is taken off),
 *   `name` how the node is called, `open` whether its details are shown now, `controls` the id of the panel that shows them, `onToggle` called when the badge is pressed
 */
export function syncBadge(card, { count, name, open, controls, onToggle }) {
  let badge = card.querySelector(":scope > .ge-broken");
  if (!count) {
    badge?.remove();
    return;
  }
  if (!badge) {
    badge = document.createElement("button");
    badge.type = "button";
    badge.className = "ge-broken";
    const number = document.createElement("span");
    number.className = "ge-broken__count";
    badge.append(icon("alert-circle", "ge-broken__icon"), number);
    badge.addEventListener("click", (event) => {
      event.stopPropagation();
      badge.onToggle?.();
    });
    badge.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && badge.getAttribute("aria-expanded") === "true") {
        event.preventDefault();
        event.stopPropagation();
        badge.onToggle?.();
      }
    });
    card.append(badge);
  }
  badge.onToggle = onToggle; // the closure of the latest drawing: the node may have been renamed since
  badge.querySelector(".ge-broken__count").textContent = String(count);
  const label = tn("editor.mapping_validity.badge", count, { node: name });
  badge.setAttribute("aria-label", label);
  badge.title = label;
  badge.setAttribute("aria-expanded", String(open));
  if (open && controls) badge.setAttribute("aria-controls", controls);
  else badge.removeAttribute("aria-controls");
}
