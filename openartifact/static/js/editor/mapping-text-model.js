/* Writing a mapping into the stored value of a setting, without a DOM (ADR-159). A mapping is a reference in the text of a setting; changing it is changing that text. This model
 * does that on the value as it is stored (ids, not names) and gives back the new value of the same setting: nothing here reads a reference by a grammar of its own. Where a reference
 * stands comes from `occurrencesOf` (mapping-lines-model.js), the one reading of the references: its `path` leads to the text inside the value and its `span` says where in that text.
 *
 * Removal takes out exactly the characters of the reference and, next to the cut, at most one space, so that no stray or double space is left where the reference stood. Words that
 * were apart stay apart, words that touched the reference are not touched and nothing is added. Separators other than a space (a comma, a new line) belong to the text and stay.
 * A value that does not hold the reference at its place any more is not written to: the answer is `null`, and the caller says why.
 *
 * Putting a reference in (`insertReference`, ADR-160) is the other direction: into an empty place the reference is the whole value, into a place that has text it is appended at the end
 * and nothing is overwritten; the maximum length of the setting is kept. */

/** The text at `path` inside a stored value (`[]` is the value itself), or `undefined` when the way leads nowhere or does not end in a text. */
export function textAt(value, path) {
  let here = value;
  for (const step of path) {
    if (here === null || typeof here !== "object" || !(step in here)) return undefined;
    here = here[step];
  }
  return typeof here === "string" ? here : undefined;
}

/** The value with the text at `path` replaced by `text`; only what lies on the way is copied, nothing that was given is changed. */
export function setAt(value, path, text) {
  if (!path.length) return text;
  const [step, ...rest] = path;
  const inner = setAt(value[step], rest, text);
  if (Array.isArray(value)) return value.map((item, at) => (at === step ? inner : item));
  return { ...value, [step]: inner };
}

const SPACE = /[ \t]/;
const isSpace = (char) => char !== undefined && SPACE.test(char);
const isEdge = (char) => char === undefined || char === "\n" || char === "\r"; // the start or the end of the text or of a row

/** What is left of `text` when the characters of `[start, end)` are cut out and, where they leave a space beside the cut, one of those goes too. */
function cut(text, start, end) {
  const before = text.slice(0, start);
  const after = text.slice(end);
  const [left, right] = [before.at(-1), after[0]];
  let rest = before + after;
  if (isSpace(left) && isSpace(right)) rest = before + after.slice(1); // two spaces met at the cut: one of them is enough
  else if (isSpace(left) && isEdge(right)) rest = before.slice(0, -1) + after; // the reference ended its row: no space is left at the end of it
  else if (isEdge(left) && isSpace(right)) rest = before + after.slice(1); // the reference began its row: no space is left at the start of it
  return rest.trim() === "" ? "" : rest;
}

/**
 * The stored value of a setting without one occurrence of a reference.
 * @param {*} value the stored value of the setting (a text, a list, an object such as the tree of conditions), as the node holds it now
 * @param {{key: string, path: (string|number)[], shown: string, span: [number, number]}} occurrence one entry of `occurrencesOf`
 * @returns {*|null} the new value of the same setting, or `null` when it must not be written: the occurrence is of a key that is no setting (starts with an underscore), or the
 *   value does not hold the reference at that place any more (it changed since the line was read)
 */
export function removeOccurrence(value, occurrence) {
  if (String(occurrence.key).startsWith("_")) return null;
  const text = textAt(value, occurrence.path);
  const [start, end] = occurrence.span;
  if (text === undefined || text.slice(start, end) !== occurrence.shown) return null;
  return setAt(value, occurrence.path, cut(text, start, end));
}

/** The number of characters of a text as the server counts them (`len` of Python: a character outside the first plane is one, not two). */
const lengthOf = (text) => [...text].length;

/**
 * The stored value of a place with a reference put in (ADR-160). Into an empty place the reference is the whole value. Into a place that has text it is appended at the end and nothing
 * of the text is touched: after one space in a place of several lines (a prose field), unless the text ends with white space already, and directly in a single-line place, where a reference
 * may continue an address or a name. The reference is the text the explorer's list gives for a value (`referenceText`, with the id of the node as the save path makes it).
 * @param {*} current the value the place holds now (a text; nothing, `null` or an empty text for an empty place)
 * @param {{multiline: boolean, maxLength: number|null}} place the place (mapping-targets-model.js)
 * @param {string} reference the reference as it is stored
 * @returns {{ok: true, value: string, appended: boolean}|{ok: false, reason: "not_text"}|{ok: false, reason: "too_long", limit: number, length: number}}
 */
export function insertReference(current, place, reference) {
  if (current !== undefined && current !== null && typeof current !== "string") return { ok: false, reason: "not_text" };
  const text = current ?? "";
  const appended = text.trim() !== "";
  const glue = appended && place.multiline && !/\s$/.test(text) ? " " : "";
  const value = appended ? `${text}${glue}${reference}` : reference;
  const length = lengthOf(value);
  if (place.maxLength && length > place.maxLength) return { ok: false, reason: "too_long", limit: place.maxLength, length };
  return { ok: true, value, appended };
}
