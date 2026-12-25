/* The icons of the page. Their paths exist once, in templates/components/icons.html, and reach the browser as one sprite file of the build
 * (web/icon_sprite.py); the URL of the sprite is on <html data-icons>. icon() draws <svg><use href="<sprite>#i-<name>">. */

const SVG = "http://www.w3.org/2000/svg";

/** @param {string} name an icon of icons.html @param {string} [className] extra classes */
export function icon(name, className = "") {
  const sprite = document.documentElement?.dataset?.icons;
  if (!sprite) throw new Error(`Unknown icon "${name}"`);
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("class", className ? `icon ${className}` : "icon");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  const use = document.createElementNS(SVG, "use");
  use.setAttribute("href", `${sprite}#i-${name}`);
  svg.append(use);
  return svg;
}
