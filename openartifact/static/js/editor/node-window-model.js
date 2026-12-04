/* The node window with two registers (card #456), without a DOM: which kinds have it, what its registers are, which settings the second one shows
 * and what changed. A kind that has the window names it with `registerNodeWindow`; a kind that does not keeps the inspector until it is switched over.
 *
 * What a kind brings (the spec):
 *   kind        the kind's name ("if")
 *   main        the first register: `key` (its id), `label()` (its name, after the kind's main task: "Conditions"), `holds` (the keys of the
 *               settings that register edits itself, so the second one does not show them twice) and `build(context)` (what it shows, node-window.js)
 *   about()     optional: a line that says what the kind does, the first thing in the second register
 * The second register is always *Settings*: the rest of the kind's settings, then the guards of the node.
 */
import { t } from "../i18n.js";

/** Up to this many settings in the second register are all shown (a default in each); more are offered one by one through *Add setting*. */
export const FEW_SETTINGS = 4;

/** The key of the second register; every kind has it. */
export const SETTINGS_KEY = "settings";

const SPECS = new Map();

/** Make the window known for a kind (replaces an earlier registration of the same kind). */
export function registerNodeWindow(spec) {
  SPECS.set(spec.kind, spec);
}

/** The spec of a kind that has the window, or null: the node then opens the inspector as before. */
export function nodeWindowOf(nodeOrKind) {
  return SPECS.get(typeof nodeOrKind === "string" ? nodeOrKind : nodeOrKind?.kind) ?? null;
}

/** The title of the window: the kind and the name of the node, "If – Check priority" (the name is not the title of the kind alone, so nothing is said twice). */
export function windowTitle(kindLabel, name) {
  return t("editor.node_window.title", { kind: kindLabel, name });
}

/**
 * The registers in order: the kind's own first, Settings second. With the parts of the slot `node-window-tabs` (`list`, in the order of the slot: the
 * built-in `main` and `settings` and the registers other distributions add) the registers follow that order, and a foreign one that applies to the node
 * is among them as `{key, label, part, foreign: true}` (a part whose key is the kind's own or Settings is left out: the keys name the tabs and their panels).
 */
export function registersOf(spec, list = null, node = null, type = null) {
  const main = { key: spec.main.key, label: spec.main.label() };
  const settings = { key: SETTINGS_KEY, label: t("editor.node_window.settings") };
  if (!list) return [main, settings];
  return list.flatMap((each) => {
    if (!each.foreign) return each.key === "main" ? [main] : each.key === SETTINGS_KEY ? [settings] : [];
    if ([main.key, SETTINGS_KEY].includes(each.key) || !each.part.applies(node, type)) return [];
    return [{ key: each.key, label: String(each.part.label ?? each.key), part: each.part, foreign: true }];
  });
}

/** The settings the second register shows: the kind's settings less those the first register holds. */
export function settingsOf(type, spec) {
  const held = new Set(spec.main.holds ?? []);
  return type.settings.filter((setting) => !held.has(setting.key));
}

/** Whether the second register shows every setting (few of them) instead of offering the optional ones through *Add setting*. */
export function showsAll(settings) {
  return settings.length <= FEW_SETTINGS;
}

/** The kind's settings with the optional ones made core, so a short list shows each one with its value (or default) at once. */
export function allShown(settings) {
  return settings.map((setting) => (setting.level === "optional" ? { ...setting, level: "core" } : setting));
}

/** What a setting holds for the node: its stored value, else the default (a setting that is not set is its default). */
export function effective(node, setting) {
  const stored = setting.stored_in === "config" ? node.config?.[setting.key] : node[setting.key];
  return stored ?? setting.default ?? null;
}

/** A copy of the node to work on: the controls write into it, the node itself stays as it is until *Done*. */
export function draftOf(node) {
  return { ...node, config: structuredClone(node.config ?? {}) };
}

/** Put a value into the draft, where the setting is stored; `null` takes it away again (the setting is its default then). */
export function writeDraft(draft, setting, value) {
  if (setting.stored_in !== "config") {
    draft[setting.key] = value;
    return;
  }
  if (value === null || value === undefined) delete draft.config[setting.key];
  else draft.config[setting.key] = value;
}

/** The settings whose value differs between the node and the draft, as `{setting, value}` to save; the value is `null` for one that went back to its default. */
export function changesOf(settings, node, draft) {
  const changes = [];
  for (const setting of settings) {
    const before = effective(node, setting);
    const after = effective(draft, setting);
    if (JSON.stringify(before) === JSON.stringify(after)) continue;
    const stored = setting.stored_in === "config" ? draft.config?.[setting.key] : draft[setting.key];
    changes.push({ setting, value: stored ?? null });
  }
  return changes;
}
