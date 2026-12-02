/* What the page tells the assistant about the screen, on request (card #289), pure: no DOM and no request here. `ui-context.js` asks the
 * readers of the page and sends what this builds; a test calls these with plain data.
 *
 * The report has a FIXED shape that the server checks again (`assistant/ui_context.py`): a path, a title, the subject (a card, a pipeline,
 * an action, an agent or a guard), the open node, and texts of listed kinds. Nothing here reads a field that holds a credential: a setting
 * of the type `credential` and any field whose key or label names a secret is left out before it is read, and the server drops it again. */

/** The bounds the server accepts. */
export const WIRE = { texts: 20, text: 20000, label: 80, name: 200, id: 64, path: 300 };

/** The kinds of text and of subject the server knows; a reader names one of these. */
export const TEXT_KINDS = ["card_body", "agent_system_prompt", "agent_user_prompt", "code", "config_text", "card_title"];
export const SUBJECT_KINDS = ["card", "pipeline", "action", "agent", "guard"];

/** The setting types whose value is plain text a person wrote (a `credential` or a number is not). */
const TEXT_TYPES = new Set(["text", "lines", "code"]);
/** A key or label that names a credential (the same words the server leaves out). */
const SECRET_NAME = /secret|passw|token|credential|auth|cookie|bearer|cert|private|apikey|(?:^|[\W_])keys?(?:$|[\W_])/i;

export function isSecretName(name) {
  return SECRET_NAME.test(String(name ?? ""));
}

const cut = (value, max) => (typeof value === "string" ? value.slice(0, max) : "");

/** The kind of text a setting of a node holds: the prompts of an agent, a script, or other configuration text. */
export function textKindOf(setting) {
  if (setting.key === "system_prompt") return "agent_system_prompt";
  if (setting.key === "user_prompt") return "agent_user_prompt";
  return setting.type === "code" ? "code" : "config_text";
}

/** The texts of a node: its settings of the type text, lines and code that have a value and are not named like a credential. */
export function settingTexts(node, settings) {
  const found = [];
  for (const setting of settings ?? []) {
    if (!TEXT_TYPES.has(setting.type) || isSecretName(setting.key) || isSecretName(setting.label)) continue;
    const stored = setting.stored_in === "config" ? node.config?.[setting.key] : node[setting.key];
    if (typeof stored !== "string" || !stored.trim()) continue;
    found.push({ kind: textKindOf(setting), label: setting.label ?? setting.key, text: stored });
  }
  return found;
}

/** A text item as the server takes it: a known kind, a label that is no credential's name, the text cut to the wire bound. */
export function textItem(kind, label, text) {
  if (!TEXT_KINDS.includes(kind) || isSecretName(label) || typeof text !== "string" || !text.trim()) return null;
  return { kind, label: cut(label, WIRE.label), text: cut(text, WIRE.text) };
}

/** The path of an address: no query and no fragment (a query can hold a token). */
export function pathOf(pathname) {
  const path = String(pathname ?? "").split(/[?#]/)[0];
  return path.startsWith("/") ? cut(path, WIRE.path) : "/";
}

function subjectItem(subject) {
  if (!subject || !SUBJECT_KINDS.includes(subject.kind)) return null;
  const item = { kind: subject.kind };
  if (Number.isInteger(subject.number) && subject.number >= 0) item.number = subject.number;
  if (subject.id) item.id = cut(String(subject.id), WIRE.id);
  if (subject.name) item.name = cut(String(subject.name), WIRE.name);
  return item;
}

function nodeItem(node) {
  if (!node?.id) return null;
  const item = { id: cut(String(node.id), WIRE.id), kind: cut(String(node.kind ?? ""), 40) };
  if (node.name) item.name = cut(String(node.name), WIRE.name);
  return item;
}

/**
 * The report from what the readers of the page found. A reader returns `{ subject?, node?, texts? }`; the first subject and the first node
 * win, the texts are joined in order (the most important reader first). Anything that is not of the fixed shape is dropped.
 */
export function buildReport({ pathname, title }, parts) {
  const texts = [];
  let subject = null;
  let node = null;
  for (const part of parts) {
    subject ??= subjectItem(part?.subject);
    node ??= nodeItem(part?.node);
    for (const item of part?.texts ?? []) {
      const made = textItem(item.kind, item.label, item.text);
      if (made && texts.length < WIRE.texts) texts.push(made);
    }
  }
  const report = { path: pathOf(pathname), title: cut(title, WIRE.name), texts };
  if (subject) report.subject = subject;
  if (node) report.node = node;
  return report;
}
