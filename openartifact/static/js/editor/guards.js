/* Guards in the pipeline editor and in the action editor (ADR-060). A guard is a definition of the guard library (the
 * Guards page) that is *attached* to a scope; it is never a node of the canvas. In a pipeline the scopes are the
 * pipeline, a stage and an action; in an action definition they are the whole action (``definition``) and each of its
 * execution nodes (``node``, the kinds whose manifest says ``guardable``). Where a scope has attachments it shows ONE
 * small shield: the graph's next to the "+" of the canvas, a stage's in its header next to its "+", a card's as a bare
 * icon in its top right corner. The card of an action in a pipeline also counts the guards INSIDE its definition
 * (mirrored: the shield's popup lists them under "In the action"). The shield's tooltip says how many guards are
 * configured there; a click opens the popup of that scope's guards (guards/guard-popover.js): their names, the on/off
 * switch and Detach, a name opens the definition in the guard editor (guards/editor-window.js). The Guard entries (the
 * "+" menu, a stage's "+", a node's menu and settings) open the same popup as "Add a guard": "New guard" makes a new
 * definition, "Attach guard" opens the attach dialog (a combobox of the guards that are not attached here yet). One
 * implementation for every scope: only the scope's type and id differ.
 * A guard that runs an action which declares inputs (ADR-177 §5.7) is given values where it is attached: the attach dialog shows the
 * rows once such a guard is chosen, the guard's row in the popup has the entry Inputs (the dialog "Guard inputs – NAME",
 * guards/inputs-dialog.js), and a place that leaves a required input without a value and without a default is marked there and in the
 * Guards section of a node window. The inputs are those of the version of the action that runs (its contract, read once per action and
 * again when it is published). The Mapping tab draws what such a place maps like a node's own references, to the card the guard watches, and its Edit
 * opens the same dialog on that input (`mappedPlaces`, `openInputsAt`, `saveInputs`, ADR-177 P7). */
import { icon } from "../components/icons.js";
import { shieldButton, updateShield } from "../components/guard-shield.js";
import { CARD_ORDER, cardIcon, placeCardIcon, removeCardIcon } from "../components/card-icons.js";
import { Modal } from "../components/modal.js";
import { request } from "../http.js";
import { t } from "../i18n.js";
import { loadContract } from "./api.js";
import { GuardEditor, loadSchema } from "../guards/editor-window.js";
import { GuardAttachDialog } from "../guards/attach-dialog.js";
import { GuardInputsDialog } from "../guards/inputs-dialog.js";
import { GuardPopover } from "../guards/guard-popover.js";
import { innerNote } from "../guards/inner-note.js";
import * as model from "../guards/model.js";

const ATTACHMENTS = "/api/guard-attachments";
const send = (url, method, data) => request(url, { method, body: data === undefined ? undefined : JSON.stringify(data) });

export class EditorGuards {
  /**
   * @param {HTMLElement} root the editor element
   * @param {{graphId: string, isAction: boolean, scopeName: (type: string, id: string) => string, actionsPath: string,
   *   pipelineSlug: () => string, confirm: (text: string, action: () => Promise<void>, options?: object) => void,
   *   guardable: (node: object) => boolean, definitionOf: (nodeId: string) => string|null,
   *   showError: (text: string) => void, redraw: () => void, source?: (scope: object) => object,
   *   explore?: (scope: object, opener: HTMLElement|null) => void}} hooks
   *   graphId: the pipeline or action definition being edited; redraw: draw the canvas again (its nodes get their
   *   shields through `decorate`); source: what a mapping field of a guard's place offers (the suggestions); explore: open the
   *   mapping explorer for a place (at the watched node, or at no node)
   */
  constructor(root, hooks) {
    this.hooks = hooks;
    this.graphId = hooks.graphId;
    this.rootType = hooks.isAction ? "definition" : "pipeline"; // what the shield next to the "+" stands for
    this.guards = [];
    this.schema = null;
    this.loaded = false;
    this.contracts = new Map(); // what the actions the guards run declare, by action id: {inputs, version, name} (ADR-177)
    this.window = new GuardEditor(new Modal(document.getElementById("guard-modal")), {
      actionUrl: (actionId) => this.#actionUrl(actionId),
      confirm: hooks.confirm,
      onSaved: () => this.load(),
      onDeleted: () => this.load(),
    });
    this.attachDialog = new GuardAttachDialog(new Modal(document.getElementById("guard-attach-modal")), {
      attach: async (guard, scope, inputValues) => {
        const body = { guard_id: guard.id, graph_id: this.graphId, scope_type: scope.type, scope_id: model.isGraphScope(scope.type) ? null : scope.id };
        if (inputValues && Object.keys(inputValues).length) body.input_values = inputValues;
        try {
          await send(ATTACHMENTS, "POST", body);
        } catch (error) {
          return error.detail ?? t("guards.change_failed"); // said in the dialog, which stays open with what was typed
        }
        return null;
      },
      attached: async (scope) => {
        await this.load();
        this.#popup("add", scope.type, scope.id, this.opener); // back to the popup, now with the guard under "Attached here"
      },
      inputsOf: async (guard) => {
        await this.#loadContracts([guard.runs_action_id]);
        return { inputs: this.inputsOf(guard), action: this.contracts.get(guard.runs_action_id) ?? { name: "" } };
      },
      source: (scope) => hooks.source?.(scope) ?? null,
      explore: (scope, opener) => hooks.explore?.(scope, opener),
    });
    const inputsModal = document.getElementById("guard-inputs-modal");
    this.inputsDialog = inputsModal
      ? new GuardInputsDialog(new Modal(inputsModal), {
          save: (attachment, values) => this.#saveInputs(attachment, values),
          source: (scope) => hooks.source?.(scope) ?? null,
          explore: (scope, opener) => hooks.explore?.(scope, opener),
          closed: () => {
            const back = this.inputsOpener;
            const focus = this.inputsReturn;
            this.inputsOpener = null;
            this.inputsReturn = null;
            if (back?.isConnected) this.#popup(this.inputsScope.mode, this.inputsScope.type, this.inputsScope.id, back); // back to the popup, with its marks as they are now
            else if (focus) (typeof focus === "function" ? focus() : focus)?.focus({ preventScroll: true }); // opened from the Mapping tab: back to what opened it
          },
        })
      : null;
    this.popover = new GuardPopover({
      chooseAttach: () => {
        this.opener = this.popover.trigger;
        this.popover.close({ restoreFocus: false });
        this.attachDialog.open({ scope: this.scope, guards: this.guards, schema: this.schema });
      },
      toggle: (attachment, on) => this.#change(() => send(`${ATTACHMENTS}/${attachment.id}/enabled`, "PUT", { enabled: on })),
      detach: (attachment) => this.#change(() => send(`${ATTACHMENTS}/${attachment.id}`, "DELETE")),
      open: (guard) => this.#openWindow(() => this.window.open(guard)),
      inputs: (attachment, guard) => this.#openInputs(attachment, guard),
      inputState: (attachment, guard) => this.inputState(attachment, guard),
      create: () => this.#openWindow(() => this.window.openNew({ attachTo: { graphId: this.graphId, ...this.scope } })),
    });
    this.rootShield = root.querySelector("[data-pipeline-shield]"); // the graph's own shield (a pipeline's or an action's)
    this.rootShield?.addEventListener("click", () => this.list(this.rootType, this.graphId, this.rootShield));
  }

  #actionUrl(actionId) {
    const from = this.hooks.pipelineSlug();
    return `${this.hooks.actionsPath}/${encodeURIComponent(actionId)}${from ? `?from=${encodeURIComponent(from)}` : ""}`;
  }

  /** Load the library with its attachments and draw the shields. The editor works without them. */
  async load() {
    try {
      const [guards, schema, lanes] = await Promise.all([request("/api/guards"), loadSchema(), request("/api/lanes")]);
      this.guards = guards;
      this.schema = model.builderSchema(schema, lanes);
      this.loaded = true;
    } catch {
      return;
    }
    // the inputs of the actions the guards of this graph run: what their rows ask and what their marks say
    await this.#loadContracts(this.guards.filter((g) => (g.attachments ?? []).some((a) => (a.graph_id ?? a.pipeline_id) === this.graphId)).map((g) => g.runs_action_id));
    this.counts = model.countsByScope(this.guards, this.graphId);
    this.#drawRootShield();
    this.hooks.redraw();
    this.#redrawLists();
  }

  /** The popup and the Guards sections of the open windows, drawn again from the guards as they are now. */
  #redrawLists() {
    this.popover.refresh(this.guards, this.schema);
    for (const section of document.querySelectorAll("[data-guard-section]")) {
      section.querySelector(".gd-names")?.replaceWith(this.#names(section.dataset.scopeType ?? "action", section.dataset.nodeId));
      section.querySelector("h3").hidden = !section.querySelector(".gd-names:not([hidden])");
    }
  }

  /** Read the contracts of these actions that are not read yet (the version that runs, `GET /api/actions/{id}/contract`) and their names.
   * An action that cannot be read is simply not in it: its guard shows no rows (the server still refuses what it cannot take). */
  async #loadContracts(ids) {
    const wanted = [...new Set(ids)].filter((id) => id && !this.contracts.has(id));
    if (!wanted.length) return;
    let names = new Map();
    try {
      names = new Map((await request("/api/actions?purpose=guard")).map((a) => [a.id, a.name]));
    } catch {
      // the names are words of the dialogs only: the rows work without them
    }
    await Promise.allSettled(
      wanted.map(async (id) => {
        const found = await loadContract("action", id);
        this.contracts.set(id, { inputs: found.inputs ?? [], version: found.version ?? null, name: names.get(id) ?? "" });
      }),
    );
  }

  /** An action was published or its draft discarded (`graph.contract_changed`): when a guard runs it, its inputs are read again and the
   * rows and marks follow. */
  async contractChanged(graphId) {
    if (!this.contracts.has(graphId)) return;
    this.contracts.delete(graphId);
    await this.#loadContracts([graphId]);
    this.#redrawLists();
  }

  /** The inputs of the action a guard runs where it is attached ([] when it needs none, or when they are not read). */
  inputsOf(guard) {
    return model.inputsOfGuard(guard, this.contracts);
  }

  /** What a place of a guard needs: whether it takes inputs at all, and the required ones it leaves without a value. */
  inputState(attachment, guard) {
    const inputs = this.inputsOf(guard);
    return { needs: inputs.length > 0, missing: model.missingInputs(inputs, attachment.input_values) };
  }

  /** The dialog "Guard inputs – NAME" of one place, from its row in the popup (the popup closes; it comes back when the dialog closes). */
  #openInputs(attachment, guard) {
    if (!this.inputsDialog) return;
    const inputs = this.inputsOf(guard);
    if (!inputs.length) return;
    this.inputsOpener = this.popover.trigger;
    this.inputsReturn = null;
    this.inputsScope = { mode: this.popover.what?.mode ?? "list", type: this.scope.type, id: this.scope.id };
    this.popover.close({ restoreFocus: false });
    const action = this.contracts.get(guard.runs_action_id) ?? { name: "", version: null };
    this.inputsDialog.open({ attachment, guard, scope: { type: attachment.scope_type, id: this.scope.id, name: this.scope.name }, inputs, action });
  }

  /** The places of the guards attached in this graph that give values to the inputs of their actions, as the Mapping tab draws them (`model.mappedPlaces`, ADR-177 P7). */
  mappedPlaces() {
    return this.loaded ? model.mappedPlaces(this.guards, this.graphId, this.contracts) : [];
  }

  /** The places of the guards attached to the node `nodeId` that take inputs, as the picker of the Mapping tab offers them (`model.inputPlacesOf`, ADR-177 P7). */
  inputPlacesOf(nodeId) {
    return this.loaded ? model.inputPlacesOf(this.guards, this.graphId, nodeId, this.contracts) : [];
  }

  /** The attachment with this id, with its guard, or null. */
  #placeOf(attachmentId) {
    for (const guard of this.guards) for (const attachment of guard.attachments ?? []) if (attachment.id === attachmentId) return { attachment, guard };
    return null;
  }

  /** What the place `attachmentId` maps now (`input_values`), or undefined when there is no such place (any more). */
  inputValuesOf(attachmentId) {
    const found = this.#placeOf(attachmentId);
    return found ? { ...(found.attachment.input_values ?? {}) } : undefined;
  }

  /** Save the whole mapping of the place `attachmentId`, the values without blank texts (the server keeps only filled rows): null, or why it was refused. The Mapping tab's Remove, Undo and Redo. */
  async saveInputs(attachmentId, values) {
    const found = this.#placeOf(attachmentId);
    if (!found) return t("editor.mapping_edit.node_gone");
    const filled = Object.fromEntries(Object.entries(values ?? {}).filter(([, text]) => String(text ?? "").trim()));
    return this.#saveInputs(found.attachment, filled);
  }

  /** The dialog "Guard inputs – NAME" of the place `attachmentId` with the focus on the field of `input`, from the Mapping tab (the Edit of a reference in the place). When it closes the focus goes
   * back to `returnTo` (an element, or a function that gives the one there is then). */
  openInputsAt(attachmentId, { input = null, returnTo = null } = {}) {
    const found = this.#placeOf(attachmentId);
    if (!this.inputsDialog || !found) return this.hooks.showError(t("guards.not_loaded"));
    const { attachment, guard } = found;
    const inputs = this.inputsOf(guard);
    if (!inputs.length) return undefined;
    if (this.popover.isOpen) this.popover.close({ restoreFocus: false });
    this.inputsOpener = null;
    this.inputsReturn = returnTo;
    const type = attachment.scope_type;
    const id = model.isGraphScope(type) ? this.graphId : attachment.scope_id;
    const action = this.contracts.get(guard.runs_action_id) ?? { name: "", version: null };
    this.inputsDialog.open({ attachment, guard, scope: { type, id, name: this.hooks.scopeName(type, id) }, inputs, action, focus: input });
    return undefined;
  }

  /** Save the whole mapping of a place (`PUT .../inputs`): null, or the server's sentence for the field. The marks and the lines of the Mapping tab follow at once. */
  async #saveInputs(attachment, values) {
    let saved;
    try {
      saved = await send(`${ATTACHMENTS}/${attachment.id}/inputs`, "PUT", { input_values: values });
    } catch (error) {
      return error.detail ?? error.message ?? t("guards.change_failed");
    }
    // the rows the popup and the sections read (the library may have been read again meanwhile): their marks follow without a reload
    const now = saved?.input_values ?? values;
    attachment.input_values = now;
    for (const guard of this.guards) for (const row of guard.attachments ?? []) if (row.id === attachment.id) row.input_values = now;
    this.#redrawLists();
    this.hooks.redraw(); // the canvas: the Mapping tab draws the lines of the place as it is now
    return null;
  }

  count(type, id) {
    return this.counts?.get(`${type}|${id}`) ?? 0;
  }

  /** The guards inside the action definition an action card runs (zero when it is not linked or in an action editor). */
  #inner(type, id) {
    const definitionId = type === "action" ? this.hooks.definitionOf?.(id) : null;
    return { definitionId, inner: model.innerOf(this.guards, definitionId) };
  }

  /** "Add a guard" for a scope, next to the control that asked for it. */
  add(type, id, trigger) {
    this.#popup("add", type, id, trigger);
  }

  /** The guards of a scope (its shield). */
  list(type, id, trigger) {
    this.#popup("list", type, id, trigger);
  }

  #popup(mode, type, id, trigger) {
    if (!this.loaded) return this.hooks.showError(t("guards.not_loaded"));
    const { definitionId, inner } = this.#inner(type, id);
    this.scope = { type, id, name: this.hooks.scopeName(type, id), definitionId, inner, actionHref: definitionId ? this.#actionUrl(definitionId) : null };
    // opened from a stage header or a card it would cover them side by side: the buttons stack there (ui-catalog.md)
    const stack = Boolean(trigger?.closest?.(".ge-node"));
    this.popover.toggle(trigger, { mode, scope: this.scope, guards: this.guards, schema: this.schema, stack });
  }

  /** Which scope a node of the editor stands for: a stage or an action in a pipeline, a guardable node in an action. */
  scopeTypeOf(node) {
    if (this.hooks.isAction) return this.hooks.guardable(node) ? "node" : null;
    return node.kind === "stage" || node.kind === "action" ? node.kind : null;
  }

  /** Called for every node the canvas draws: what can be watched gets its shield (or loses it). */
  decorate(node, el) {
    const type = this.scopeTypeOf(node);
    if (!type) return;
    const host = type === "stage" ? el.querySelector(".ge-stage__header") : el;
    if (!host) return;
    const count = this.count(type, node.id) + this.#inner(type, node.id).inner.length;
    let shield = type === "stage" ? host.querySelector(":scope > [data-guard-shield]") : cardIcon(host, "guard");
    if (!count) {
      if (type === "stage") shield?.remove();
      else removeCardIcon(host, "guard");
      return;
    }
    const name = this.hooks.scopeName(type, node.id);
    if (shield) {
      updateShield(shield, count, name);
      return;
    }
    shield = shieldButton(count, name);
    shield.addEventListener("click", (event) => {
      event.stopPropagation();
      this.list(type, node.id, shield);
    });
    if (type === "stage") host.insertBefore(shield, host.querySelector("[data-stage-add]"));
    else placeCardIcon(host, "guard", CARD_ORDER.guard, shield); // the card's icon list: the mock pin sits left of it
  }

  #drawRootShield() {
    const button = this.rootShield;
    if (!button) return;
    const count = this.count(this.rootType, this.graphId);
    if (this.hooks.bar) this.hooks.bar.set("guard", Boolean(count));
    else button.hidden = !count;
    if (count) updateShield(button, count, this.hooks.scopeName(this.rootType, this.graphId));
    if (!count && this.popover.isOpen && this.popover.trigger === button) this.popover.close({ restoreFocus: false });
  }

  /** The "Guards" section of the settings of an action (in a pipeline) or of a node (in an action): the names of its
   * guards and "Add guard". */
  section(node, { button = true } = {}) {
    const type = this.scopeTypeOf(node) ?? "action";
    const section = document.createElement("div");
    section.className = "ge-inspector__section ge-guard-section";
    section.dataset.guardSection = "";
    const heading = document.createElement("h3");
    heading.textContent = t("guards.guards");
    section.append(heading);
    section.dataset.nodeId = node.id;
    section.dataset.scopeType = type;
    section.append(this.#names(type, node.id));
    const { definitionId, inner } = this.#inner(type, node.id);
    if (inner.length) section.append(...this.#innerNames(inner, definitionId ? this.#actionUrl(definitionId) : null));
    heading.hidden = Boolean(section.querySelector(".gd-names[hidden]")) && !inner.length; // nothing to say, nothing shown: no empty area
    if (!button) return section; // the node window has Add guard in its footer (card #456)
    const add = document.createElement("button");
    add.type = "button";
    add.className = "button button--ghost button--sm";
    add.dataset.addGuard = "";
    add.setAttribute("aria-haspopup", "dialog");
    add.setAttribute("aria-expanded", "false");
    add.append(icon("shield"), document.createTextNode(t("guards.add_guard")));
    add.addEventListener("click", () => this.add(type, node.id, add));
    section.append(add);
    return section;
  }

  /** The guards inside the action this card runs: a caption, their names (muted, off ones struck through), the note that they belong to the
   * action and the link to it. No switch and no Detach: only the action can change them. */
  #innerNames(inner, actionHref) {
    const caption = document.createElement("p");
    caption.className = "popover__caption gd-inner-caption";
    caption.textContent = t("guards.in_the_action_named", { name: model.innerHolderName(inner) || t("guards.inner_this_action") });
    const list = document.createElement("ul");
    list.className = "gd-names gd-names--inner";
    list.dataset.innerGuards = "";
    for (const { attachment, guard } of inner) {
      const item = document.createElement("li");
      item.classList.toggle("is-off", !attachment.enabled);
      const where = model.innerScopeText(attachment);
      item.textContent = `${guard.name}: ${where}${attachment.enabled ? "" : ` (${t("components.switch.off")})`}`;
      list.append(item);
    }
    return [caption, list, ...innerNote(inner, actionHref)];
  }

  /** The names of a scope's guards (muted while off), or the note that none watches it. */
  #names(type, id) {
    const attached = model.attachedTo(this.guards, type, id);
    if (!attached.length) return Object.assign(document.createElement("ul"), { className: "gd-names", hidden: true });
    const list = document.createElement("ul");
    list.className = "gd-names";
    for (const { attachment, guard } of attached) {
      const item = document.createElement("li");
      item.classList.toggle("is-off", !attachment.enabled);
      item.textContent = attachment.enabled ? guard.name : `${guard.name} (${t("components.switch.off")})`;
      // a required input of the guard's action without a value here: the same mark as the guard's row in the popup (ADR-177 §5.7)
      const { missing } = this.inputState(attachment, guard);
      if (missing.length) {
        const text = t("guards.inputs.missing", { inputs: missing.join(", ") });
        const mark = document.createElement("span");
        mark.className = "gd-names__mark";
        mark.dataset.missing = "";
        mark.title = text;
        mark.setAttribute("role", "img");
        mark.setAttribute("aria-label", text);
        mark.append(icon("alert-triangle", "gd-mark"));
        item.append(" ", mark);
      }
      list.append(item);
    }
    return list;
  }

  async #change(call) {
    try {
      await call();
    } catch (error) {
      this.hooks.showError(error.detail ?? t("guards.change_failed"));
    }
    await this.load();
  }

  async #openWindow(show) {
    try {
      await show();
    } catch (error) {
      this.hooks.showError(error.message || t("guards.not_loaded"));
    }
  }
}
