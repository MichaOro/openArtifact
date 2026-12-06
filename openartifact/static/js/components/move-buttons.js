/* Two arrow buttons that move an entry one place up or down (kept on purpose).
 *
 * The board's settings (Status, Labels) used these before the drag grip of `sortable.js` replaced them (ADR-097, addition); the owner decided to keep
 * the component for a place that wants arrows instead of a grip. Today the *Then* rows of a card rule use it (rule-editor.js, ADR-071 addendum 8) and the rows of an Edit Fields node on a small screen (field-rows.js). No
 * clean-up, dead-code, Clean-Code/SOLID or architecture audit may delete it (docs/guides/development.md, "Code kept on purpose"); an audit lists it as
 * "kept by the owner's decision".
 *
 *   const buttons = moveButtons({ name: "Review", onMove: (step) => ..., index: 2, last: 5 });   parent.append(buttons.up, buttons.down);
 *   buttons.update({ index: 0, last: 5 })   (the first entry cannot go up, the last cannot go down)
 *
 * `onMove(-1)` and `onMove(1)` are called; the owner changes its order (the pure helper for ids is `movedOrder` in `state-model.js`,
 * `label-model.js`). Labels come from the generic texts `common.move_up` / `common.move_down` (`{name}`).
 */
import { icon } from "./icons.js";
import { t } from "../i18n.js";

function arrow(glyph, label, onClick) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "icon-button icon-button--sm";
  button.setAttribute("aria-label", label);
  button.title = label;
  button.append(icon(glyph));
  button.addEventListener("click", onClick);
  return button;
}

/**
 * @param {{name: string, onMove: (step: -1 | 1) => void, index?: number, last?: number}} options
 *   `name`: what the buttons move (it goes into their labels); `index`/`last`: the entry's place and the last place (the ends are disabled)
 * @returns {{up: HTMLButtonElement, down: HTMLButtonElement, update: (place: {index: number, last: number}) => void}}
 */
export function moveButtons({ name, onMove, index = 1, last = 2 }) {
  const up = arrow("arrow-up", t("common.move_up", { name }), () => onMove(-1));
  const down = arrow("arrow-down", t("common.move_down", { name }), () => onMove(1));
  const update = (place) => {
    up.disabled = place.index <= 0;
    down.disabled = place.index >= place.last;
  };
  update({ index, last });
  return { up, down, update };
}
