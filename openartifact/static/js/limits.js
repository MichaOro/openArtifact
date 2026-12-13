/* The sizes the user set (Settings > Personal > Execution, ADR-178) as the browser reads them: the one source of every place that holds a text to the
 * content length (the counters of the content fields, the node settings that have no length from the server, the Markdown view). The page carries
 * them as stored when it was rendered (`<script type="application/json" id="size-limits">`, `i18n/web.py` `size_limits_json`); a change in Settings
 * reaches an open page when it is loaded again. With no such block (a unit test, a page without it) the standard length holds: never less. */

/** The standard length of a content text in characters (`BODY_MAX_LENGTH`, ADR-142): the least the setting allows. */
export const CONTENT_CHARS_STANDARD = 100_000;

let read = null;

/**
 * The sizes in a block's text; anything that is not a whole number of at least the standard is the standard.
 * @param {string|null|undefined} text the JSON of the block
 * @returns {{content_max_chars: number}}
 */
export function limitsOf(text) {
  let data = null;
  try {
    data = JSON.parse(text ?? "");
  } catch {
    data = null;
  }
  const chars = data?.content_max_chars;
  return { content_max_chars: Number.isInteger(chars) && chars >= CONTENT_CHARS_STANDARD ? chars : CONTENT_CHARS_STANDARD };
}

/** The sizes of this page (read once: they change with a new page). */
export function pageLimits() {
  if (read === null) read = limitsOf(globalThis.document?.getElementById?.("size-limits")?.textContent);
  return read;
}

/** The length of a content text in characters, as stored when the page was rendered. */
export function contentChars() {
  return pageLimits().content_max_chars;
}

/** Read the block again on the next question (the unit tests, which build their own page). */
export function forgetLimits() {
  read = null;
}
