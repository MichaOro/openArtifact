/* The one place of the browser that says what the name of a declared value may look like (ADR-186). The rule is the server's
 * (`openartifact/validation/names.py`): the page carries its profiles as it was rendered (`<script type="application/json" id="name-rules">`,
 * `i18n/web.py` `name_rules_json`) and this module is the only reader. With no such block (a unit test, a page without it) the built-in default
 * below holds; `tests/test_name_rules.py` fails when it differs from the server's profiles. Never write a pattern for such a name anywhere else. */

/** The profiles as the server describes them (`profiles_json()`): the first paint, and the unit tests, never the rule on its own. */
export const DEFAULT_PROFILES = {
  data_name: { pattern: "[A-Za-z_][A-Za-z0-9_]{0,31}", max_length: 32, python: false, reserved: [], reserved_prefix: "", keywords: [] },
  python_variable: {
    pattern: "[A-Za-z_][A-Za-z0-9_]{0,63}",
    max_length: 64,
    python: true,
    reserved: ["context", "result"],
    reserved_prefix: "__",
    keywords: ["False", "None", "True", "and", "as", "assert", "async", "await", "break", "class", "continue", "def", "del", "elif", "else", "except", "finally", "for", "from", "global", "if", "import", "in", "is", "lambda", "nonlocal", "not", "or", "pass", "raise", "return", "try", "while", "with", "yield"],
  },
};

let read = null;

/**
 * The profiles in a block's text; anything that is not an object of profiles with a pattern is the default.
 * @param {string|null|undefined} text the JSON of the block
 */
export function profilesOf(text) {
  let data = null;
  try {
    data = JSON.parse(text ?? "");
  } catch {
    data = null;
  }
  const valid = data && typeof data === "object" && Object.values(data).every((p) => p && typeof p.pattern === "string");
  return valid ? { ...DEFAULT_PROFILES, ...data } : DEFAULT_PROFILES;
}

/** The profiles of this page (read once: they change with a new page). */
export function pageProfiles() {
  if (read === null) read = profilesOf(globalThis.document?.getElementById?.("name-rules")?.textContent);
  return read;
}

/** Read the block again on the next question (the unit tests). */
export function forgetProfiles() {
  read = null;
}

/** The longest name of a profile, in characters (for `maxLength` of an input). */
export function nameMax(profile) {
  return pageProfiles()[profile].max_length;
}

/**
 * Why `value` is no name of `profile`: `"name_format"` (the shape or the length) or `"name_reserved"` (a word of the code or one the application keeps), or null.
 * @param {string} profile the key of a profile of the server (`data_name`, `python_variable`)
 * @param {unknown} value the name as typed
 */
export function validateName(profile, value) {
  const rule = pageProfiles()[profile];
  if (typeof value !== "string" || !new RegExp(`^${rule.pattern}$`).test(value)) return "name_format";
  if (rule.python && (rule.keywords.includes(value) || rule.reserved.includes(value) || (rule.reserved_prefix && value.startsWith(rule.reserved_prefix)))) return "name_reserved";
  return null;
}

/** The shape of a name of `profile` as the source of a regular expression, to compose a grammar of references from (`${input.NAME}`). */
export const namePattern = (profile) => pageProfiles()[profile].pattern;

/** Whether `value` is a name of `profile`. */
export const isName = (profile, value) => validateName(profile, value) === null;
