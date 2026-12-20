/* Changing a mapping in the Mapping tab (ADR-159, ADR-160, ADR-163): remove one reference, put one in, change or move one, undo and redo. This is the part of the editor that joins the pure models (mapping-text-model.js cuts
 * a reference out of the stored value of a setting or puts one in, mapping-history.js remembers the change) to the editor's one save path of the settings. It writes only the one setting that
 * holds or takes the reference, as one request; a removal only when that setting still holds the reference where the line was read, a creation always on what the setting holds now, appended
 * and never overwriting; what a change did is said in the alert bar with the button that undoes it.
 *
 * A reference in the place of a guard attached to a node (key `guard:<attachment id>`, ADR-177 P7) is no setting: it is read from the attachment and written with the place's whole mapping
 * (`deps.guardInputs`, `PUT /api/guard-attachments/{id}/inputs`), by the same Remove, Delete, Undo and Redo, and the picker puts a new reference into one of its inputs (a place of
 * mapping-targets-model.js) or moves one there the same way. Edit of a reference that stands in a guard's place opens the dialog "Guard inputs – NAME" (the editor does that).
 *
 * What it does not do: the nodes and the connections of the flow are never touched, a reference is the only thing that goes or comes, and nothing is stored in the browser. */
import { t } from "../i18n.js";
import { flushDirty } from "./persist-policy.js";
import { MappingHistory } from "./mapping-history.js";
import { placeLabelOf, settingLabelOf } from "./mapping-details.js";
import { GUARD_KEY } from "./mapping-lines-model.js";
import { removeOccurrence } from "./mapping-text-model.js";
import { choiceOf } from "./mapping-picker-model.js";
import { planEdit } from "./mapping-edit-model.js";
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
   * @param {{read: (attachmentId: string) => object|undefined, write: (attachmentId: string, values: object) => Promise<string|null>}} [deps.guardInputs] the places of guards: what one maps now
   *   (undefined when the attachment is not there) and the save of its whole mapping (null, or why it was refused)
   */
  constructor({ nodes, saveSetting, placesOf, alert, canvas, select, bar, guardInputs = null }) {
    this.nodes = nodes;
    this.saveSetting = saveSetting;
    this.guardInputs = guardInputs;
    this.placesOf = placesOf;
    this.alert = alert;
    this.canvas = canvas;
    this.select = select;
    this.history = new MappingHistory();
    this.ordered = Promise.resolve(); // the step asked for last: the next one starts when it has finished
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

  /** What the place `key` of the node `nodeId` holds now: a setting of the node, or the mapping of a guard's place (`guard:<attachment id>`). `{found: false}` when the node or the attachment is gone. */
  #read(nodeId, key) {
    if (String(key).startsWith(GUARD_KEY)) {
      const value = this.guardInputs?.read(key.slice(GUARD_KEY.length));
      return value === undefined ? { found: false } : { found: true, value };
    }
    const node = this.nodes.get(nodeId);
    return node ? { found: true, value: node.config?.[key] } : { found: false };
  }

  /** Write the place `key` of the node `nodeId`: the one save path of a setting, or the save of a guard's place; null, or why it was refused. */
  #write(nodeId, key, value) {
    if (String(key).startsWith(GUARD_KEY)) return this.guardInputs ? this.guardInputs.write(key.slice(GUARD_KEY.length), value) : Promise.resolve(t("editor.mapping_edit.node_gone"));
    return this.saveSetting(this.nodes.get(nodeId), { key, stored_in: "config" }, value);
  }

  /** Run a step (Remove, Edit, Create, Undo, Redo) when the one asked for before it has finished, whatever it did: steps take effect in the order they were asked for, so that one never reads what the one before is still writing. */
  #inOrder(run) {
    const result = this.ordered.then(run);
    this.ordered = result.then(
      () => {},
      () => {},
    );
    return result;
  }

  /** Take one reference out of the setting that holds it (or out of the place of a guard attached to the node). */
  removeReference(occurrence) {
    return this.#inOrder(() => this.#removeReference(occurrence));
  }

  async #removeReference(occurrence) {
    await flushDirty(); // text typed in a field and not left yet is saved first: the write below replaces one setting, but never one that is behind
    const node = this.nodes.get(occurrence.reader);
    const now = node ? this.#read(node.id, occurrence.key) : { found: false };
    const before = now.value;
    const next = now.found ? removeOccurrence(before, occurrence) : null;
    if (next === null) return this.alert.show(t("editor.mapping_edit.stale"), { autoHide: NOTICE });
    const message = await this.#write(node.id, occurrence.key, next);
    if (message) return this.alert.show(t("editor.mapping_edit.refused", { reason: message }), { autoHide: NOTICE });
    const words = { reference: displayText(occurrence.shown, this.nodes), node: displayName(node), setting: placeLabelOf(node, occurrence) };
    const label = occurrence.guard ? t("editor.mapping_edit.removed_guard", words) : t("editor.mapping_edit.removed", words);
    this.history.record({ label, patches: [{ nodeId: node.id, key: occurrence.key, before, after: this.#read(node.id, occurrence.key).value }] });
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
  createReference(what) {
    return this.#inOrder(() => this.#createReference(what));
  }

  async #createReference({ sourceId, targetId, placeId, entry, name = null }) {
    await flushDirty(); // text typed in a field and not left yet is saved first: the place is read after it
    const node = this.nodes.get(targetId);
    const place = node ? this.placesOf(node).places.find((each) => each.id === placeId) : null;
    const source = this.nodes.get(sourceId);
    const choice = choiceOf({ entry, place, nodes: this.nodes, sourceName: source ? displayName(source) : "", name });
    if (!choice.ready) return { ok: false, message: t(`editor.mapping_create.why_${choice.why}`, { limit: choice.limit ?? place?.create?.limit, length: choice.length, max: place?.create?.max, node: node ? displayName(node) : "" }) };
    const message = await this.#write(node.id, place.key, choice.value);
    if (message) return { ok: false, message: t("editor.mapping_edit.refused", { reason: message }) };
    const words = { reference: displayText(choice.reference, this.nodes), node: displayName(node), setting: place.words, name: choice.name };
    const label = t(place.kind === "new_field" ? "editor.mapping_create.created_field" : place.kind === "new_row" ? "editor.mapping_create.created_row" : "editor.mapping_create.created", words);
    this.history.record({ label, patches: [{ nodeId: node.id, key: place.key, before: place.value, after: this.#read(node.id, place.key).value }] });
    this.#syncButtons();
    this.#notice(label, "undo");
    return { ok: true };
  }

  /**
   * Change one reference that stands in a setting (ADR-163): another value in the same place, the same value in another place (a move, into the same node or into another one), or both. The
   * old place must still hold the reference where the line was read, and what the user saw in the picker is what is written, else nothing is. A replacement is one request; a move into
   * another setting is two, written **new place first**, then the old one cleared, so that a refusal between them leaves the reference in both places and never in none: the first write
   * is then put back at once, and when that fails as well the state is said in words and the entry of the history holds what stays written. One entry of the history, so one Undo takes it all back.
   * @param {{occurrence: object, sourceId: string, targetId: string, placeId: string|null, entry: object|null, changed: boolean, name?: string|null, expected?: object[]|null}} what
   *   `occurrence` an entry of `occurrencesOf`, `entry` the value chosen (null while the one that stands there is kept), `changed` whether the value was changed, `placeId` null for the place the
   *   reference stands in now, `expected` the patches the picker showed (a change of the settings meanwhile is refused)
   * @returns {Promise<{ok: true, lineId?: string}|{ok: false, message: string}>} `message` says why nothing was written (the picker shows it and keeps its choice)
   */
  editReference(what) {
    return this.#inOrder(() => this.#editReference(what));
  }

  async #editReference({ occurrence, sourceId, targetId, placeId, entry, changed, name = null, expected = null }) {
    await flushDirty(); // text typed in a field and not left yet is saved first: the places are read after it
    const source = this.nodes.get(sourceId);
    const plan = planEdit({ occurrence, entry, changed, nodes: this.nodes, targetId, placeId, placesOf: this.placesOf, sourceName: source ? displayName(source) : "", name });
    if (!plan.ready) return { ok: false, message: t(`editor.mapping_create.why_${plan.why}`, { limit: plan.limit, length: plan.length, max: 32 }) };
    if (expected && JSON.stringify(expected) !== JSON.stringify(plan.patches.map((patch) => patch.after))) return { ok: false, message: t("editor.mapping_edit.changed_meanwhile") };
    const written = [];
    for (const patch of plan.patches) {
      const node = this.nodes.get(patch.nodeId);
      const message = node ? await this.#write(patch.nodeId, patch.key, patch.after) : t("editor.mapping_edit.node_gone");
      if (message) return this.#failedMove(plan, written, message);
      patch.after = this.#read(patch.nodeId, patch.key).value; // what the server kept (it normalises): what the history expects
      written.push(patch);
    }
    const label = this.#editLabel(plan, occurrence);
    this.history.record({ label, patches: written });
    this.#syncButtons();
    const lineId = `${sourceId}>${targetId}`;
    if (this.canvas.mapping.model.lines.some((line) => line.id === lineId)) this.select({ type: "mapping", id: lineId }); // the line of the changed reference, with the focus on it
    else this.canvas.focusNode(targetId);
    this.#notice(label, "undo");
    return { ok: true, lineId };
  }

  /** The words of a change for the notice and the history: what was replaced, or what was moved from where to where. */
  #editLabel(plan, occurrence) {
    const word = (nodeId, key) => ({ node: displayName(this.nodes.get(nodeId)), setting: this.#settingWords(nodeId, key) });
    const reference = displayText(plan.reference, this.nodes);
    if (plan.kind === "replace") return t("editor.mapping_edit.changed", { before: displayText(occurrence.shown, this.nodes), after: reference, ...word(occurrence.reader, occurrence.key) });
    const [into, out] = plan.patches;
    const [to, from] = [word(into.nodeId, into.key), word(out?.nodeId ?? into.nodeId, out?.key ?? into.key)];
    return t("editor.mapping_edit.moved", { reference, from: from.node, fromSetting: from.setting, to: to.node, toSetting: to.setting });
  }

  /** A write of a change was refused: what an earlier write of it did is put back; when that is refused too, the state is said in words and the history keeps what stays written. */
  async #failedMove(plan, written, reason) {
    const words = (patch) => ({ node: displayName(this.nodes.get(patch.nodeId)), setting: this.#settingWords(patch.nodeId, patch.key) });
    if (!written.length) return { ok: false, message: t("editor.mapping_edit.refused", { reason }) };
    const failed = words(plan.patches[written.length]);
    const stays = [];
    for (const patch of [...written].reverse()) {
      const node = this.nodes.get(patch.nodeId);
      const back = node ? await this.#write(patch.nodeId, patch.key, patch.before) : "gone";
      if (back) stays.push(patch);
    }
    if (!stays.length) return { ok: false, message: t("editor.mapping_edit.move_rolled_back", { reason, ...failed }) };
    const [into] = stays.map(words);
    this.history.record({ label: t("editor.mapping_edit.put_in", into), patches: stays });
    this.#syncButtons();
    this.alert.show(t("editor.mapping_edit.move_half", { reason, ...into, from: failed.node, fromSetting: failed.setting }), { autoHide: NOTICE, retryLabel: t("editor.mapping_edit.undo"), action: () => this.step("undo") });
    return { ok: true };
  }

  /** What a place is called in a notice: the setting of the node, or the guard of a guard's place ("Guard "G""). */
  #settingWords(nodeId, key) {
    const node = this.nodes.get(nodeId);
    if (!String(key).startsWith(GUARD_KEY)) return settingLabelOf(node, key);
    return (node ? this.placesOf(node).places.find((place) => place.key === key)?.group : null) ?? key;
  }

  /** Undo the last mapping change (`"undo"`) or do the last undone one again (`"redo"`); the user is told what happened. */
  step(which) {
    return this.#inOrder(() => this.#step(which));
  }

  async #step(which) {
    if (!this.canvas.mapping.on) return;
    await flushDirty();
    const result = await this.history[which]({ read: (nodeId, key) => this.#read(nodeId, key), write: (nodeId, key, value) => this.#write(nodeId, key, value) });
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
