/* The icons of the page. Their shapes exist once, in templates/components/icons.html; the server makes one sprite of them,
 * /static/<build>/icons.svg, and a page draws an icon as <svg class="icon"><use href="...icons.svg#name"/></svg>. This module is
 * served under the same build, so the sprite is found relative to it. The stroke is the rule `.icon` of base.css. */

const SVG = "http://www.w3.org/2000/svg";
const SPRITE = new URL("../../icons.svg", import.meta.url).href;

/** @param {string} name an icon of icons.html @param {string} [className] extra classes */
export function icon(name, className = "") {
  const svg = document.createElementNS(SVG, "svg");
  svg.classList.add("icon", ...className.split(" ").filter(Boolean));
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  const use = document.createElementNS(SVG, "use");
  use.setAttribute("href", `${SPRITE}#${name}`);
  svg.append(use);
  return svg;
}
