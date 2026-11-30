/* The size and the lines of the number icons of a collapsed lane (components/card-id-icon.js, card #213, ADR-115). Pure.
 *
 * EVERY icon has one width that always has room for three digits, whatever the numbers are: nothing jumps when the highest number of a lane
 * changes. A number of four or more digits is spread over lines of three digits, counted from the right, one group per line (the highest
 * digits on the first line); the highest number of the lane decides how many lines every icon of that lane has, so the size changes only at the
 * moment a lane gets its first number with four digits. The "#" stands in the first column of every line that has digits, the digits stand
 * right-aligned in the three columns after it (the same rule for one line and for many, so the icons read alike):
 *
 *     #7        #1001        #1234567
 *                #  1         #   1
 *                # 001        # 234
 *                             # 567
 *
 * The rule is the same for any length. A shorter number of the lane leaves its first lines empty and keeps the right edge. */

/** How many digits a line holds, and so how wide every icon is. */
export const COLUMNS = 3;

const digitsOf = (number) => String(Math.max(0, Math.trunc(Number(number)) || 0)).length;

/**
 * The shape of the icons of a lane.
 * @param {number[]} numbers the numbers of the cards of the lane
 * @returns {{digits: number, cols: number, rows: number, multiline: boolean}} `cols` is always the three digit columns, `rows` the lines
 */
export function layoutOf(numbers) {
  const digits = Math.max(1, ...numbers.map(digitsOf));
  const rows = Math.ceil(digits / COLUMNS);
  return { digits, cols: COLUMNS, rows, multiline: rows > 1 };
}

/**
 * The lines of one number in a layout: `{mark, digits}` per line, the `mark` ("#") only in a line that has digits.
 * @param {number} number @param {{rows: number}} layout
 * @returns {{mark: string, digits: string}[]}
 */
export function idRows(number, layout) {
  const text = String(Math.trunc(Number(number)));
  const groups = [];
  for (let end = text.length; end > 0; end -= COLUMNS) groups.unshift(text.slice(Math.max(0, end - COLUMNS), end));
  const lines = [...Array(Math.max(0, layout.rows - groups.length)).fill(""), ...groups];
  return lines.map((digits) => ({ mark: digits ? "#" : "", digits }));
}

/** The number as one text, for the accessible name and the tooltip. */
export const plainText = (number) => `#${number}`;
