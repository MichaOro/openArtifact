/* A small label on a connection: a rounded box with a short text, centred on the middle of the line (the way back of a loop says "repeats" in the editor and
 * how often it was gone along, "×8", on the flow page). SVG only; the colours are the tokens of editor.css (`.ge-edge__pill`). */
const NS = "http://www.w3.org/2000/svg";
const HEIGHT = 18;

/** How wide the pill for `text` is: the glyphs of a 10px label are about 6.5 wide; the box needs no exact measure. */
export const pillWidth = (text) => Math.max(HEIGHT, text.length * 6.5 + 14);

/**
 * The pill for `text` at the middle of `line` (an SVG path that is in the document, so its length is known), or at the length `at` along it.
 * @param {SVGPathElement} line @param {string} text @param {string} [name] a second class, so a caller can find and replace its own
 * @param {number|null} [at] the length along the line where the pill is centred
 */
export function edgePill(line, text, name = "", at = null) {
  const middle = line.getPointAtLength(at ?? line.getTotalLength() / 2);
  const group = document.createElementNS(NS, "g");
  group.setAttribute("class", `ge-edge__pill ${name}`.trim());
  group.setAttribute("transform", `translate(${middle.x} ${middle.y})`);
  const label = document.createElementNS(NS, "text");
  label.textContent = text;
  const width = pillWidth(text);
  const box = document.createElementNS(NS, "rect");
  for (const [key, value] of Object.entries({ x: -width / 2, y: -HEIGHT / 2, width, height: HEIGHT, rx: HEIGHT / 2 })) box.setAttribute(key, String(value));
  group.append(box, label);
  return group;
}
