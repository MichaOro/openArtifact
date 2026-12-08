/* Changing a mapping in the Mapping tab (ADR-159, ADR-160): remove one reference, put one in, undo and redo. This is the part of the editor that joins the pure models (mapping-text-model.js cuts
 * a reference out of the stored value of a setting or puts one in, mapping-history.js remembers the change) to the editor's one save path of the settings. It writes only the one setting that
 * holds or takes the reference, as one request; a removal only when that setting still holds the reference where the line was read, a creation always on what the setting holds now, appended
 * and never overwriting; what a change did is said in the alert bar with the button that undoes it.
 *
 * What it does not do: the nodes and the connections of the flow are never touched, a reference is the only thing that goes or comes, and nothing is stored in the browser. */
import { t } from "../i18n.js";
import { flushDirty } from "./persist-policy.js";
import { MappingHistory } from "./mapping-history.js";
import { settingLabelOf } from "./mapping-details.js";
import { removeOccurrence } from "./mapping-text-model.js";
import { choiceOf } from "./mapping-picker-model.js";
import { displayName } from "./geometry.js";
import { displayText } from "./reference-names.js";

const NOTICE = 9000; // how long the notice of a change stays (ms)

export class MappingEdit {
  /**
   * @param {object} deps
   * @param {Map<string, object>} deps.nodes the nodes of the graph, as the editor holds them
   * @param {(node: object, setting: {key: string, stored_in: string}, value: *) => Promise<string|null>} deps.saveSetting the editor's save path of a setting: null, or why it was refused
   * @param {(node: object) => {places: object[]}} deps.placesOf the places of a node (mapping-targets-model.js, with what the editor knows of its agent)
   * @param {import("../components/alert-bar.js").AlertBar} deps.alert where a change is told, with the button that undoes it
   * @param {import("./canvas.js").Canvas} deps.canvas the canvas (the details of the selected line, the focus, whether the Mapping view is shown)
   * @param {(selection: {type: string, id: string}|null) => void} deps.select the editor's selection
   * @param {HTMLElement|null} deps.bar the group of the Undo and Redo buttons in the toolbar (`[data-mapping-history]`)
   */
  constructor({ nodes, saveSetting, placesOf, alert, canvas, select, bar }) {
    this.nodes = nodes;
    this.saveSetting = saveSetting;
    this.placesOf = placesOf;
    this.alert = alert;
    this.canvas = canvas;
    this.select = select;
    this.history = new MappingHistory();
    this.bar = bar;
    this.undoButton = bar?.querySelector("[data-mapping-undo]") ?? null;
    this.redoButton = bar?.querySelector("[data-mapping-redo]") ?? null;
    this.undoButton?.addEventListener("click", () => this.step("undo"));
    this.redoButton?.addEventListener("click", () => this.step("redo"));
    this.#syncButtons();
  }

  /** The Mapping view was shown or left: the buttons are shown with it, and a notice with a button of its own does not outlive it (undo is for the Mapping view). */
  show(on) {
    if (this.bar) this.bar.hidden = !on;
    if (!on && this.alert.action) this.alert.hide();
  }

  /** The graph was replaced by what the server has (a change from outside, a failed save): what the history remembers is not what is there, so it is forgotten. */
  forget() {
    this.history.clear();
    this.#syncButtons();
  }

  /** What Delete on a line does: a line of one reference removes it; a line of several does not guess, it opens the references and puts the focus on the first Remove. */
  deleteLine(line) {
    if (line.occurrences.length === 1) return this.removeReference(line.occurrences[0]);
    this.select({ type: "mapping", id: line.id });
    this.canvas.details?.focusRemove(0);
    this.alert.show(t("editor.mapping_edit.pick_one", { count: line.occurrences.length }), { autoHide: NOTICE, tone: "info" });
    return undefined;
  }

  /** Take one reference out of the setting that holds it. */
  async removeReference(occurrence) {
    await flushDirty(); // text typed in a field and not left yet is saved first: the write below replaces one setting, but never one that is behind
    const node = this.nodes.get(occurrence.reader);
    const before = node?.config?.[occurrence.key];
    const next = node ? removeOccurrence(before, occurrence) : null;
    if (next === null) return this.alert.show(t("editor.mapping_edit.stale"), { autoHide: NOTICE });
    const message = await this.saveSetting(node, { key: occurrence.key, stored_in: "config" }, next);
    if (message) return this.alert.show(t("editor.mapping_edit.refused", { reason: message }), { autoHide: NOTICE });
    const words = { reference: displayText(occurrence.shown, this.nodes), node: displayName(node), setting: settingLabelOf(node, occurrence.key) };
    const label = t("editor.mapping_edit.removed", words);
    this.history.record({ label, patches: [{ nodeId: node.id, key: occurrence.key, before, after: this.nodes.get(node.id)?.config?.[occurrence.key] }] });
    this.#syncButtons();
    this.#keepFocus(node.id);
    this.#notice(label, "undo");
    return undefined;
  }

  /**
   * Put the reference of one value into one place of a node: a text place gets the reference as its whole value when it was empty, else the reference is appended at the end; a row, a part
   * of a condition or of a list is the same for that part; a new row, line or Output field is added, with the reference as its value. One request holding that one setting, one entry of the
   * history, so that one Undo takes the field away again. The value of the place is read now, not when the picker was drawn, so what was typed since is kept.
   * @param {{sourceId: string, targetId: string, placeId: string, entry: object, name?: string|null}} what `entry` a row of the explorer's tree that has a `reference` (mapping-model.js), `placeId`
   *   the id of a place of the target, `name` the name the user gave to a new field or row (null: the suggested one)
   * @returns {Promise<{ok: true}|{ok: false, message: string}>} `message` says why nothing was written (the picker shows it and keeps its choice)
   */
  async createReference({ sourceId, targetId, placeId, entry, name = null }) {
    await flushDirty(); // text typed in a field and not left yet is saved first: the place is read after it
    const node = this.nodes.get(targetId);
    const place = node ? this.placesOf(node).places.find((each) => each.id === placeId) : null;
    const source = this.nodes.get(sourceId);
    const choice = choiceOf({ entry, place, nodes: this.nodes, sourceName: source ? displayName(source) : "", name });
    if (!choice.ready) return { ok: false, message: t(`editor.mapping_create.why_${choice.why}`, { limit: choice.limit ?? place?.create?.limit, length: choice.length, max: place?.create?.max, node: node ? displayName(node) : "" }) };
    const message = await this.saveSetting(node, { key: place.key, stored_in: "config" }, choice.value);
    if (message) return { ok: false, message: t("editor.mapping_edit.refused", { reason: message }) };
    const words = { reference: displayText(choice.reference, this.nodes), node: displayName(node), setting: place.words, name: choice.name };
    const label = t(place.kind === "new_field" ? "editor.mapping_create.created_field" : place.kind === "new_row" ? "editor.mapping_create.created_row" : "editor.mapping_create.created", words);
    this.history.record({ label, patches: [{ nodeId: node.id, key: place.key, before: place.value, after: this.nodes.get(node.id)?.config?.[place.key] }] });
    this.#syncButtons();
    this.#notice(label, "undo");
    return { ok: true };
  }

  /** Undo the last mapping change (`"undo"`) or do the last undone one again (`"redo"`); the user is told what happened. */
  async step(which) {
    if (!this.canvas.mapping.on) return;
    await flushDirty();
    const result = await this.history[which]({
      read: (nodeId, key) => {
        const node = this.nodes.get(nodeId);
        return node ? { found: true, value: node.config?.[key] } : { found: false };
      },
      write: (nodeId, key, value) => this.saveSetting(this.nodes.get(nodeId), { key, stored_in: "config" }, value),
    });
    this.#syncButtons();
    const undoing = which === "undo";
    if (result.status === "empty") this.alert.show(t(undoing ? "editor.mapping_edit.nothing_to_undo" : "editor.mapping_edit.nothing_to_redo"), { autoHide: 4000, tone: "info" });
    else if (result.status === "conflict") this.alert.show(t(result.reason === "gone" ? "editor.mapping_edit.conflict_gone" : undoing ? "editor.mapping_edit.conflict_undo" : "editor.mapping_edit.conflict_redo"), { autoHide: NOTICE });
    else if (result.status === "refused") this.alert.show(t("editor.mapping_edit.refused", { reason: result.message }), { autoHide: NOTICE });
    else if (result.status === "done") this.#notice(t(undoing ? "editor.mapping_edit.undone" : "editor.mapping_edit.redone", { label: result.entry.label }), undoing ? "redo" : "undo");
  }

  /** Ctrl/Cmd+Z undoes, Ctrl/Cmd+Shift+Z and Ctrl/Cmd+Y do again; only while the Mapping view is shown and only when no text is being edited (its own undo is the field's). True when the key was taken. */
  onKey(event) {
    if (!this.canvas.mapping.on || event.altKey || !(event.ctrlKey || event.metaKey)) return false;
    const key = event.key.toLowerCase();
    const which = key === "z" ? (event.shiftKey ? "redo" : "undo") : key === "y" && !event.shiftKey ? "redo" : null;
    if (!which) return false;
    event.preventDefault();
    this.step(which);
    return true;
  }

  /** The notice of a change, with the button that takes it back (or does it again). */
  #notice(text, then) {
    this.alert.show(text, { autoHide: NOTICE, tone: "info", retryLabel: t(`editor.mapping_edit.${then}`), action: () => this.step(then) });
  }

  /** After a change the focus may have been on what is gone (the Remove button of the line's last reference): it goes to the node that held the reference, so the keys keep working. */
  #keepFocus(nodeId) {
    const active = document.activeElement;
    if (!active || active === document.body) this.canvas.focusNode(nodeId);
  }

  #syncButtons() {
    const set = (button, enabled) => {
      if (button) button.disabled = !enabled;
    };
    set(this.undoButton, this.history.canUndo);
    set(this.redoButton, this.history.canRedo);
  }
}
