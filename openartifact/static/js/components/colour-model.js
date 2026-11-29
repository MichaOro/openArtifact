/* Colours without the page (ADR-071 addendum): the hex notation the card rules take, and the contrast of two colours (WCAG 2.x), so a field can say that a
 * text colour will be hard to read. */

const HEX = /^#?([0-9a-f]{3}|[0-9a-f]{6})$/i;

/** `#RGB` or `#RRGGBB` (the `#` may be left out) as upper-case `#RRGGBB`; null when the text is no colour. */
export function normaliseHex(text) {
  const match = HEX.exec(String(text ?? "").trim());
  if (!match) return null;
  const digits = match[1].toUpperCase();
  return `#${digits.length === 3 ? [...digits].map((c) => c + c).join("") : digits}`;
}

/** `[r, g, b]` (0 to 255) of a hex colour, or null. */
export function rgbOf(hex) {
  const full = normaliseHex(hex);
  if (!full) return null;
  return [1, 3, 5].map((at) => Number.parseInt(full.slice(at, at + 2), 16));
}

/** The hex colour of a CSS `rgb(…)` / `rgba(…)` value as the browser reports it, or null (also for a fully transparent one). */
export function hexOfCss(value) {
  const match = /^rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)(?:[\s,/]+([\d.]+))?/.exec(String(value ?? ""));
  if (!match || (match[4] !== undefined && Number(match[4]) === 0)) return null;
  return `#${[match[1], match[2], match[3]].map((n) => Number(n).toString(16).padStart(2, "0")).join("")}`.toUpperCase();
}

/** The relative luminance of a colour (0 black to 1 white). */
export function luminance(hex) {
  const rgb = rgbOf(hex);
  if (!rgb) return null;
  const [r, g, b] = rgb.map((v) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** The contrast ratio of two colours, 1 to 21; null when one of them is no colour. */
export function contrast(a, b) {
  const x = luminance(a);
  const y = luminance(b);
  if (x === null || y === null) return null;
  const [light, dark] = x >= y ? [x, y] : [y, x];
  return (light + 0.05) / (dark + 0.05);
}

/** Below this ratio large text is hard to read (WCAG: 3 for large text, 4.5 for normal text; the card's text is small, so 4.5). */
export const READABLE = 4.5;

/** `colour` laid over `surface` with the share `alpha` (0 to 1), as `#RRGGBB`; null when one of them is no colour. */
export function blend(colour, surface, alpha) {
  const top = rgbOf(colour);
  const under = rgbOf(surface);
  if (!top || !under) return null;
  const mixed = top.map((v, at) => Math.round(v * alpha + under[at] * (1 - alpha)));
  return `#${mixed.map((n) => n.toString(16).padStart(2, "0")).join("")}`.toUpperCase();
}

/** The text colour that reads best on a colour: black or white. */
export const inkOn = (hex) => ((contrast(hex, "#000000") ?? 0) >= (contrast(hex, "#FFFFFF") ?? 0) ? "#000000" : "#FFFFFF");

/** The text colour for a chip filled with `colour` at the share `alpha` over `surface`: black or white, whichever reads better on that fill (null: no colour). */
export const chipInk = (colour, surface = "#FFFFFF", alpha = 0.32) => {
  const fill = blend(colour, surface, alpha);
  return fill ? inkOn(fill) : null;
};
