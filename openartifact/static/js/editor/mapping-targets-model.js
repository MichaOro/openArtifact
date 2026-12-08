/* Where a mapping can go in a node, without a DOM (ADR-160): the places of a node that take a reference, derived from what the server says of its settings. A mapping is a reference
 * in the text of a setting (`${node:ID.output}`), so a place is a setting whose text takes references; the picker of the Mapping tab lists the places of the node a value is dragged to.
 *
 * What counts is decided by the type of the setting and its `references` flag, not by the name of a kind (ADR-079 addendum 1):
 *   - `text` and `lines` with `references` of `context` or `all` are places, when the setting is shown for the node (`shown_when`, as in the node window). The place is the whole text.
 *   - `references: "prompt"` (the prompts of an agent) is no place: a prompt takes the artifact and the inputs only, a node's value reaches an agent through its inputs.
 *   - `code` is no place: a reference appended to a query or a JSON text may break it.
 *   - what is made of rows or of parts (the `name = value` rows of the inputs of an agent, of Edit Fields and of the files of a script; the tree of conditions, the changes of an
 *     Artifact node, the values of the fields of an Output) is mapped in the node window in this step: `elsewhere` lists such settings, so that the picker can say so.
 *   - every other type (a select, a number, a switch, a credential ...) takes no reference.
 * A setting that takes its value from another definition (`inherits`) and has none of its own is listed but cannot take a reference: appending to the text that shows would overwrite it.
 *
 * Nothing here writes: mapping-text-model.js `insertReference` makes the new value of a place. */
import { isShown } from "./settings-plan.js";

/** The `text` and `lines` settings that hold one `name = value` row for each thing they take. A reference appended to the end of such a text lands in the last row, which is not what
 * the user means; they are mapped in the node window until the places of rows exist. By the key of the setting: the description of a setting does not say that it holds rows. */
export const ROW_SETTINGS = new Set(["inputs", "fields", "input_files"]);

/** Why a node has no place (the picker and the message of a drop say it in words): `window` its references are mapped in the node window, `prompt` it takes only prompts, `code` its
 * only text is code, `inherited` its texts are the definition's until the node sets one, `none` nothing in its settings takes a reference. */
export const REASONS = ["window", "prompt", "code", "inherited", "none"];

const TEXT_TYPES = ["text", "lines"];
const TAKES = ["context", "all"];

/** What a setting holds for the node now: its stored text, else the default of the setting (what applies when nothing is stored). */
function textOf(node, setting) {
  const stored = node.config?.[setting.key];
  return stored ?? setting.default ?? "";
}

/**
 * The places of a node.
 * @param {{config?: object}} node the node (its `config` holds the stored values)
 * @param {object[]} settings the settings of its kind as the server describes them (`type`, `references`, `shown_when`, `max_length`, `names`, `inherits`, `section`)
 * @param {{rows?: Set<string>}} [options] `rows` the settings that hold rows (`ROW_SETTINGS`)
 * @returns {{places: {id: string, key: string, label: string, section: string, level: string, multiline: boolean, maxLength: number|null, names: string|null, help: string, text: string, state: "empty"|"text", disabled: "inherited"|"not_text"|null}[], elsewhere: {key: string, label: string}[], reason: string|null}}
 *   `places` in the order of the settings; `elsewhere` the settings that take references and are mapped in the node window; `reason` null when there is a place that can take a
 *   reference now, else one of `REASONS`
 */
export function placesOf(node, settings = [], { rows = ROW_SETTINGS } = {}) {
  const places = [];
  const elsewhere = [];
  let prompt = false;
  let code = false;
  for (const setting of settings) {
    if (setting.stored_in !== "config" || !isShown(settings, node, setting)) continue;
    const takes = TAKES.includes(setting.references);
    if (setting.references === "prompt") prompt = true;
    else if (setting.type === "code") code ||= takes;
    else if (setting.type === "conditions" || setting.type === "changes" || (setting.type === "fields" && setting.field_extra === "value")) elsewhere.push({ key: setting.key, label: setting.label });
    else if (TEXT_TYPES.includes(setting.type) && takes && rows.has(setting.key)) elsewhere.push({ key: setting.key, label: setting.label });
    else if (TEXT_TYPES.includes(setting.type) && takes) places.push(placeOf(node, setting));
  }
  const usable = places.some((place) => !place.disabled);
  const reason = usable ? null : places.length ? "inherited" : elsewhere.length ? "window" : prompt ? "prompt" : code ? "code" : "none";
  return { places, elsewhere, reason };
}

function placeOf(node, setting) {
  const text = textOf(node, setting);
  const stored = node.config?.[setting.key];
  const readable = typeof text === "string";
  const inherited = Boolean(setting.inherits) && (stored === undefined || stored === null);
  return {
    id: setting.key,
    key: setting.key,
    label: setting.label,
    section: setting.section ?? "definition",
    level: setting.level ?? "core",
    multiline: setting.type === "lines",
    maxLength: setting.max_length ?? null,
    names: setting.names ?? null,
    help: setting.help ?? "",
    text: readable ? text : "",
    state: readable && text.trim() !== "" ? "text" : "empty",
    disabled: !readable ? "not_text" : inherited ? "inherited" : null,
  };
}

/** The places whose label, key or help holds every word of `query` (all of them when there is none). */
export function filterPlaces(places, query) {
  const words = String(query ?? "").toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return places;
  return places.filter((place) => {
    const own = `${place.label} ${place.key} ${place.help}`.toLowerCase();
    return words.every((word) => own.includes(word));
  });
}
