/* The length of a content text against the content length in effect (ADR-178 addendum 4), as pure functions (tests/js/content-length-model.test.mjs):
 * how the server counts, what the line under a content field says and the sentence that refuses a longer text. The field never cuts a text: it
 * says how long it is and the form does not send it (components/content-length.js). */
import { contentChars } from "../limits.js";
import { language, t } from "../i18n.js";

/** The characters of a text as the server counts them (code points, Python's `len`): a surrogate pair of UTF-16 is one character. */
export function charactersOf(text) {
  const value = String(text ?? "");
  let pairs = 0;
  for (let i = 0; i < value.length - 1; i += 1) {
    const high = value.charCodeAt(i);
    if (high >= 0xd800 && high <= 0xdbff) {
      const low = value.charCodeAt(i + 1);
      if (low >= 0xdc00 && low <= 0xdfff) {
        pairs += 1;
        i += 1;
      }
    }
  }
  return value.length - pairs;
}

/**
 * How long a text is against the most it may be.
 * @param {string} text
 * @param {number} [most] the content length (default: the page's, limits.js)
 * @returns {{length: number, most: number, over: boolean}}
 */
export function measure(text, most = contentChars()) {
  const length = charactersOf(text);
  return { length, most, over: length > most };
}

/** From this part of the length on, the line under a field shows the count: a short text has no line (the field's layout stays as it was). */
export const SHOWN_FROM = 0.9;

/** Whether the line under a field is shown: near the length, or over it. */
export function isShown({ length, most, over }) {
  return over || (length > 0 && length >= Math.ceil(most * SHOWN_FROM));
}

/** A number with the thousands separator of the page's language. */
export function formatCount(value, lang = language()) {
  try {
    return Number(value).toLocaleString(lang);
  } catch {
    return Number(value).toLocaleString();
  }
}

/** Where the user changes the length, as a sentence names it (the server's sentence says the same: `limits.CONTENT_SETTING`). */
export function contentSetting() {
  return t("components.content_length.setting");
}

/** The sentence that refuses a text of `length` characters, with the most and the setting. */
export function tooLongSentence(length, most = contentChars()) {
  return t("components.content_length.too_long", { length: formatCount(length), most: formatCount(most), setting: contentSetting() });
}

/** The line under a content field: the count against the most, or the sentence when the text is longer. */
export function lengthLine({ length, most, over }) {
  return over ? tooLongSentence(length, most) : t("components.content_length.count", { length: formatCount(length), most: formatCount(most) });
}

/** The sentence when `text` is longer than the content length, else null. */
export function lengthProblem(text, most = contentChars()) {
  const state = measure(text, most);
  return state.over ? tooLongSentence(state.length, most) : null;
}
