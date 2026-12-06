/* What the user sees in a field that takes references is never an id (ADR-082 addendum 1). In storage, in the API and in MCP a reference to a
 * node is `${node:<uuid>.field}`; in the editor the user reads and writes `${node:<name>.field}`, the name as the card shows it (an action with
 * its number: `Test: Code und HTTP #4`). It is only a way of showing text, nothing is resolved here: two pure conversions, tested on their own.
 *
 *   const names = new ReferenceNames(() => nodes);
 *   names.display(stored)    stored text -> what the field shows     names.stored(shown)    what the field shows -> stored text
 *
 * Names that nodes share carry ` #1`, ` #2` ... after them (the marker of an action placed twice, for every kind), so the way back is unambiguous. An id that no node has
 * any more is shown as `(deleted node)` (`(deleted node 2)` for a second one) and goes back to its own id when the field is saved: a reference to a
 * deleted node is not destroyed by a save, the publish check reports it. A readable form that names no node stays as written (text the user
 * typed that the check will report). The old form `${(Name).field}` is neither shown differently nor changed. */
import { t } from "../i18n.js";
import { labelsFor } from "./reference-completion.js";

export { labelsFor };

const ID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
const STORED_HEAD = new RegExp(`\\$\\{node:(${ID})\\.`, "g");
const ANY_HEAD = /\$\{node:([^}\r\n]*)/g;
const STARTS_WITH_ID = new RegExp(`^${ID}\\.`);

/** `convert` applied to every text of a value, at any depth of a list or an object; the shape and every other value (numbers, flags, null) stay as they are.
 * The one walk that every conversion of a structured value uses, so no place has a walk of its own. */
function mapTexts(value, convert) {
  if (typeof value === "string") return convert(value);
  if (Array.isArray(value)) return value.map((item) => mapTexts(item, convert));
  if (value !== null && typeof value === "object") return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, mapTexts(item, convert)]));
  return value;
}

export class ReferenceNames {
  /** @param {() => object[]} nodes the nodes of the graph being edited (read at every conversion: a rename shows at once) */
  constructor(nodes) {
    this.nodes = nodes;
    this.goneByLabel = new Map();
    this.goneById = new Map();
  }

  #gone(id) {
    let label = this.goneById.get(id);
    if (!label) {
      const word = t("editor.reference_completion.gone");
      label = this.goneById.size ? `(${word} ${this.goneById.size + 1})` : `(${word})`;
      this.goneById.set(id, label);
      this.goneByLabel.set(label, id);
    }
    return label;
  }

  /** Stored text -> the text a field shows: `${node:<uuid>.` becomes `${node:<name>.`. */
  display(text) {
    const value = String(text ?? "");
    if (!value.includes("${node:")) return value;
    const labels = labelsFor(this.nodes());
    return value.replace(STORED_HEAD, (_, id) => `\${node:${labels.get(id) ?? this.#gone(id)}.`);
  }

  /** The text a field shows -> stored text: `${node:<name>.` becomes `${node:<uuid>.`; what names no node (or two) is left as written. */
  stored(text) {
    const value = String(text ?? "");
    if (!value.includes("${node:")) return value;
    const byLabel = new Map();
    for (const [id, label] of labelsFor(this.nodes())) byLabel.set(label, id);
    for (const [label, id] of this.goneByLabel) byLabel.set(label, id);
    const known = [...byLabel.keys()].sort((a, b) => b.length - a.length); // the longest name first: "Check #1" before "Check"
    return value.replace(ANY_HEAD, (whole, rest) => {
      if (STARTS_WITH_ID.test(rest)) return whole; // an id already: nothing to do
      const label = known.find((candidate) => rest.startsWith(`${candidate}.`));
      return label ? `\${node:${byLabel.get(label)}.${rest.slice(label.length + 1)}` : whole;
    });
  }

  /** `display` for every text of a value of any shape (a text, a list, an object such as the tree of conditions): what a control shows of what is stored. */
  displayValue(value) {
    return mapTexts(value, (text) => this.display(text));
  }

  /** `stored` for every text of a value of any shape: what a control sends. The same converter must do both ways, it remembers the nodes that are gone. */
  storedValue(value) {
    return mapTexts(value, (text) => this.stored(text));
  }
}

/** Stored text -> the text the user reads, for a graph's nodes given as a list or a Map (the canvas holds a Map): the one conversion every short
 * text uses (the line under a card's name, the inspector's subtitle), so no id is ever read (ADR-082 addendum 3). */
export function displayText(text, nodes) {
  const list = nodes instanceof Map ? [...nodes.values()] : (nodes ?? []);
  return new ReferenceNames(() => list).display(text);
}

/** A node's config with every text shown by names (ids replaced), for the short texts that read the config. A text inside an object or a list
 * (the condition tree of an If node, card #450) is converted too; the shape stays as it is. */
export function displayConfig(config, nodes) {
  if (!config) return config;
  const shown = {};
  for (const [key, value] of Object.entries(config)) shown[key] = mapTexts(value, (text) => displayText(text, nodes));
  return shown;
}
