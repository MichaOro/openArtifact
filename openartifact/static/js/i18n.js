/* The translations in the browser (ADR-056): the same `t` and `plural` as the server's (openartifact/i18n). The dictionary of the
 * page's language is a classic script (`/static/<build>/i18n/<lang>.js`, ADR-190) that the head names with `defer`, ahead of the
 * module scripts: they run in document order, so it has set the global below before any module runs and `t` is synchronous.
 * The data block `<script type="application/json" id="i18n">` names the language, the languages and the file. English is the
 * source; a key that is nowhere shows as it is. A script that did not load leaves the keys and logs one error.
 * No module another module imports may wait at its top level: Safari 15 to 26 runs its importers out of order (WebKit bug
 * 242740, tests/test_module_top_level_await.py).
 *
 * t(KEY) ; t(KEY, { subject: "x" }) ; plural(KEY, 3) -> "3 executions" (KEY: a dotted key of en.json)
 * (plural looks for `key.<category>` by Intl.PluralRules, then `key.other`; `{count}` is filled in). */

let state = { lang: "en", languages: [{ code: "en", name: "English" }], messages: {} };

/** Install a dictionary: `{lang, languages?, messages}` (also what tests use). */
export function loadI18n(payload) {
  state = { lang: payload.lang ?? "en", languages: payload.languages ?? [{ code: payload.lang ?? "en", name: payload.lang ?? "en" }], messages: payload.messages ?? {} };
}

/** What the dictionary script sets (`DICTIONARY_GLOBAL` in `openartifact/i18n/containers.py`); only this module reads it. */
const DICTIONARY_GLOBAL = "__openartifactDictionary";

if (typeof document !== "undefined" && document.getElementById) {
  const block = document.getElementById("i18n");
  if (block) {
    try {
      const meta = JSON.parse(block.textContent);
      const messages = globalThis[DICTIONARY_GLOBAL];
      if (!messages) console.error(`i18n.js: the dictionary script ${meta.src} did not load; texts show as their keys`);
      loadI18n({ ...meta, messages: messages ?? {} });
    } catch {
      /* a broken block leaves the keys as they are */
    }
  }
} else if (typeof process !== "undefined" && process.getBuiltinModule) {
  // Under Node (the unit tests) there is no page: the English source file is the dictionary, so a test sees the same
  // texts as a visitor and a key that is not in it shows up as the key.
  const { readFileSync } = process.getBuiltinModule("node:fs");
  const url = new URL("../../i18n/locales/en.json", import.meta.url);
  loadI18n({ lang: "en", messages: JSON.parse(readFileSync(url, "utf8")) });
}

/** The page's language code. */
export const language = () => state.lang;

/** The languages that exist: [{code, name}]. */
export const languages = () => state.languages;

/** `{name}` replaced by the variable of that name; an unknown placeholder stays. */
function fill(text, variables) {
  return variables ? text.replace(/\{([A-Za-z_][A-Za-z0-9_]*)\}/g, (whole, name) => (name in variables ? String(variables[name]) : whole)) : text;
}

/** The text of a key with the variables put in; the key itself when nothing has it. */
export function t(key, variables) {
  const found = state.messages[key];
  return fill(found ?? key, variables);
}

/** The text of `key.<category>` for the count (`{count}` is filled in), else `key.other`, else the key. */
export function plural(key, count, variables) {
  let category;
  try {
    category = new Intl.PluralRules(state.lang).select(count);
  } catch {
    category = count === 1 ? "one" : "other";
  }
  const found = state.messages[`${key}.${category}`] ?? state.messages[`${key}.other`];
  return fill(found ?? key, { count, ...variables });
}

/** The usual short name for `plural` in code that has a local noun-counting helper of its own. */
export const tn = plural;

/** Choose a language: remembered in a cookie the server reads, then the page is loaded again in it. */
export function chooseLanguage(code) {
  document.cookie = `oa_lang=${encodeURIComponent(code)}; Path=/; Max-Age=${365 * 24 * 3600}; SameSite=Lax`;
  window.location.reload();
}
