/* The mapping explorer (editor/mapping-model.js is its model): every value a mapping can take from the nodes of the graph, as a tree with a text for each
 * value, a search line, and a click that puts the reference in the mapping field that has the focus (else it is copied). It is ONE window for the whole
 * editor: the node is only what it opens at, so the user can open it at one node, undock it, close the node's window, go to another node and map there while
 * the explorer stays open and switches from node to node.
 *
 *   - docked beside the canvas with a splitter, undocked as a window that moves freely (the moves are those of the assistant's window), or, below 640 px, a
 *     sheet over the editor;
 *   - it belongs to the view: it is closed when the view is left (the page's `pagehide`), it opens docked, and NOTHING of it is stored: not the place, not the
 *     size, not the choice (no `sessionStorage`, no `localStorage`; tests/js/explorer-model.test.mjs and the browser test say so);
 *   - the node windows are modal dialogs, which make the rest of the page inert. While one is open the explorer's element lives INSIDE the topmost open one (the
 *     only place that stays operable, as the lists of a field do: "inside a dialog it would hide behind it"), at the same place on the screen, and goes back
 *     to where it was when the dialog closes. So the user maps in the dialog and looks things up in the explorer at the same time.
 *
 * The list of values is the suggestions' own (mapping-model.js `mappingCandidates`); a reference goes in through `insertCompletion`, the form the suggestions
 * write, and the field is told with an `input` event as after a suggestion. */
import { icon } from "../components/icons.js";
import { copyText } from "../components/copy-button.js";
import { currentCardFields, refreshCardFields } from "./reference-suggest.js";
import { activate, buildTree, filterTree, fitsField, insertCompletion, keyStep, mappingCandidates, rootOfNode, visibleRows, withAvailability, withKinds } from "./mapping-model.js";
import { availabilityAt } from "./availability-model.js";
import { loopNamesAt } from "./loop-model.js";
import { canFloat, clampPos, clampWidth, DEFAULT_WIDTH, dragPos, firstFloatPos, floatSize, keyPos, modalOrder, modeFor, topModal, widthAfterDrag, widthAfterKey } from "./explorer-model.js";
import { t, tn } from "../i18n.js";

let count = 0;

function make(tag, className = "", text = null) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== null) el.textContent = text;
  return el;
}

function iconButton(name, label, className = "icon-button icon-button--sm") {
  const button = make("button", className);
  button.type = "button";
  button.title = label;
  button.setAttribute("aria-label", label);
  button.append(icon(name));
  return button;
}

/** Whether an element is a field that takes `${...}` references (suggest-references marks it). */
const isMappingField = (el) => el instanceof HTMLElement && el.matches("input[aria-autocomplete='list'], textarea[aria-autocomplete='list']") && el.dataset.referenceScope !== undefined;

export class MappingExplorer {
  /**
   * @param {{main: HTMLElement, source: () => {nodes: () => object[], edges?: () => object[], contracts?: Function, answers?: Function}, kinds: (kind: string) => object|undefined, toggleButton?: HTMLElement|null, offered?: (() => object[])|null}} deps
   *   `main`: the area beside which it docks (it gets `data-explorer="docked"`); `source`: what the editor says of the graph (the one the suggestions read);
   *   `edges` (optional) are the connections: with them the explorer says, opened at a node, whether each value is there for that node and offers the
   *   `${loop.NAME}` the node may read;
   *   `kinds`: the description of a kind; `toggleButton`: the symbol in the editor's corner that opens and closes it; `offered`: the kinds the "+" menu offers
   *   here, which the explorer lists after the nodes of the graph when it is opened with no node (the symbol under the "+"), so that the user can browse them
   */
  constructor({ main, source, kinds, toggleButton = null, offered = null }) {
    this.main = main;
    this.source = source;
    this.kinds = kinds;
    this.toggleButton = toggleButton;
    this.offered = offered;
    this.id = `mx-${(count += 1)}`;
    this.isOpen = false;
    this.#reset();
    this.#build();
    this.toggleButton?.addEventListener("click", () => (this.isOpen ? this.close() : this.open()));
    window.addEventListener("pagehide", () => this.close()); // the view is left (also into the back/forward cache): it is closed when it comes back
    window.addEventListener("resize", () => this.isOpen && this.#layout());
    document.addEventListener("focusin", (event) => this.#watchField(event.target), true);
  }

  // ── state: all of it is in memory and goes with the view ───────────

  #reset() {
    this.chosen = "docked"; // the mode the user chose (a narrow screen overrides it: modeFor)
    this.width = DEFAULT_WIDTH;
    this.pos = null; // the floating window's corner {x, y}
    this.selected = null; // the id of the root the explorer was opened at or switched to
    this.seenFrom = null; // the id of the node the availability of the values is seen from (the selected one), when the graph decides it
    this.browsing = false; // opened with no node: the kinds of the "+" menu are listed too
    this.query = "";
    this.openIds = new Set();
    this.focusId = null;
    this.roots = [];
    this.field = null; // the mapping field that had the focus last
    this.modals = []; // the open modal windows in the order they were opened
    this.overRect = null;
  }

  // ── building the element ───────────────────────────────────────────

  #build() {
    const id = this.id;
    this.slot = make("aside", "mx-slot");
    this.slot.hidden = true;
    this.splitter = make("div", "mx-splitter");
    this.splitter.setAttribute("role", "separator");
    this.splitter.setAttribute("aria-orientation", "vertical");
    this.splitter.tabIndex = 0;
    this.splitter.setAttribute("aria-label", t("editor.mapping.resize"));
    this.panel = make("section", "mx glass");
    this.panel.id = id;
    this.panel.dataset.mappingExplorer = "";
    this.panel.setAttribute("role", "region");
    this.panel.setAttribute("aria-labelledby", `${id}-title`);
    this.panel.hidden = true;
    const header = make("header", "mx__header");
    this.handle = make("div", "mx__handle");
    this.handle.setAttribute("role", "group");
    this.handle.dataset.label = t("editor.mapping.move");
    this.title = make("h2", "mx__title", t("editor.mapping.title"));
    this.title.id = `${id}-title`;
    this.handle.append(this.title);
    const tools = make("div", "mx__tools");
    this.dockButton = iconButton("window", t("editor.mapping.undock"));
    this.dockButton.dataset.explorerDock = "";
    this.closeButton = iconButton("x", t("editor.mapping.close"));
    this.closeButton.dataset.explorerClose = "";
    tools.append(this.dockButton, this.closeButton);
    header.append(this.handle, tools);
    const bar = make("div", "mx__searchbar");
    this.search = make("input", "mx__search field__control");
    this.search.type = "search";
    this.search.id = `${id}-search`;
    this.search.setAttribute("aria-label", t("editor.mapping.search_label"));
    this.search.placeholder = t("editor.mapping.search_placeholder");
    this.search.autocomplete = "off";
    this.search.setAttribute("aria-controls", `${id}-tree`);
    bar.append(this.search);
    this.reader = make("p", "mx__reader"); // the node the availability is seen from (shown while a node is selected and the graph decides)
    this.reader.hidden = true;
    this.tree = make("div", "mx__tree");
    this.tree.id = `${id}-tree`;
    this.tree.setAttribute("role", "tree");
    this.tree.setAttribute("aria-label", t("editor.mapping.tree_label"));
    this.note = make("p", "mx__note");
    this.note.setAttribute("role", "status");
    this.status = make("p", "mx__status"); // what the last click did: said politely, and shown
    this.status.setAttribute("role", "status");
    this.panel.append(header, bar, this.reader, this.tree, this.note, this.status);
    this.slot.append(this.splitter);
    this.main.append(this.slot);
    document.body.append(this.panel);
    this.#bind();
  }

  #bind() {
    this.closeButton.addEventListener("click", () => this.close());
    this.dockButton.addEventListener("click", () => this.#setChosen(this.chosen === "floating" ? "docked" : "floating"));
    this.search.addEventListener("input", () => {
      this.query = this.search.value;
      this.#render();
    });
    this.search.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        this.#focusRow(this.focusId ?? this.#rows()[0]?.id);
      } else if (event.key === "Escape" && this.query) {
        event.preventDefault();
        event.stopPropagation();
        this.search.value = this.query = "";
        this.#render();
      }
    });
    // the rows never take the focus from a field: a click puts the reference in it
    this.tree.addEventListener("mousedown", (event) => event.target.closest("[role=treeitem]") && event.preventDefault());
    this.tree.addEventListener("click", (event) => {
      const row = event.target.closest("[role=treeitem]");
      if (row) this.#activate(row.dataset.rowId, false);
    });
    this.tree.addEventListener("keydown", (event) => this.#treeKey(event));
    this.panel.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !event.defaultPrevented) {
        event.preventDefault();
        event.stopPropagation(); // the node window below must not take this Escape as its own
        this.close();
        return;
      }
      if (event.key === "Enter" && event.target === this.search) event.preventDefault();
    });
    this.panel.addEventListener("pointerenter", () => this.isOpen && this.#refresh(false));
    this.panel.addEventListener("focusin", () => this.isOpen && this.#refresh(false));
    this.#bindMoves();
  }

  // ── opening and closing ────────────────────────────────────────────

  /**
   * Open the explorer, or, when it is open, go to a node. `nodeId` preselects that node: its tree opens and the row has the focus; without it nothing is
   * preselected and the search line has the focus. `rootId` preselects a root that is no node (the guard values: the note of a guard action's Trigger).
   * @param {{nodeId?: string|null, rootId?: string|null, opener?: HTMLElement|null}} [options] `opener`: the control to give the focus back to when the explorer is closed from the keyboard
   */
  open({ nodeId = null, rootId = null, opener = null } = {}) {
    const wasOpen = this.isOpen;
    if (opener) this.opener = opener;
    this.isOpen = true;
    this.browsing = !nodeId && !rootId; // at a node the explorer lists what that node can take from the graph; with nothing chosen it also shows what each kind would leave
    this.panel.hidden = false;
    this.toggleButton?.setAttribute("aria-expanded", "true");
    this.#refresh(true);
    this.#layout(); // in its place first (docked: in the slot beside the canvas): a window that is open already takes the element from where it stands
    if (!wasOpen) this.#watchModals();
    if (nodeId) {
      this.#select(rootOfNode(this.roots, nodeId)?.id ?? null);
      if (!this.selected) this.#say(t("editor.mapping.node_has_none"), true);
      else this.#refresh(true); // what the node reads: its loop values, and whether each value is there for it
    } else if (rootId) {
      this.#select(this.roots.some((r) => r.id === rootId) ? rootId : null);
    }
    this.#render();
    refreshCardFields().then((changed) => changed && this.isOpen && this.#refresh());
    // a menu that was chosen from gives the focus back to its button as it closes: the explorer takes it after that
    requestAnimationFrame(() => {
      // the user may have moved on already (into the explorer or its splitter, or into a field to fill): the focus is theirs then
      if (!this.isOpen || this.panel.contains(document.activeElement) || this.slot.contains(document.activeElement) || isMappingField(document.activeElement)) return;
      if (this.selected) this.#focusRow(this.selected);
      else if (!wasOpen || !nodeId) this.search.focus();
    });
  }

  /** The graph changed (it was loaded, a node was picked or renamed): read the list again when the explorer is open. */
  update() {
    if (this.isOpen) this.#refresh(false);
  }

  close() {
    if (!this.isOpen) return;
    const hadFocus = this.panel.contains(document.activeElement);
    const back = this.opener;
    this.isOpen = false;
    this.observer?.disconnect();
    this.observer = null;
    this.panel.hidden = true;
    this.slot.hidden = true;
    delete this.main.dataset.explorer;
    this.toggleButton?.setAttribute("aria-expanded", "false");
    this.#host(null);
    this.#reset(); // nothing of it stays: the next opening is docked, with nothing chosen
    this.search.value = "";
    this.tree.replaceChildren();
    this.reader.hidden = true;
    this.reader.textContent = "";
    this.status.textContent = this.note.textContent = "";
    if (hadFocus) (back?.isConnected ? back : this.toggleButton)?.focus?.({ preventScroll: true });
  }

  // ── what is shown ──────────────────────────────────────────────────

  /** Read the list again (what the graph says now); the tree is drawn again only when it changed, or when `force` says so. */
  #refresh(force = true) {
    const source = this.source();
    // the node the explorer is at is the one that reads: the loop values it may read and whether each value is there for it follow the connections
    const reader = this.selected?.startsWith("node:") ? this.selected.slice("node:".length) : null;
    const edges = source.edges ? source.edges() : null;
    const loopNames = reader && edges ? loopNamesAt(source.nodes(), edges, reader) : [];
    const states = reader && edges ? availabilityAt(source.nodes(), edges, reader) : null;
    const all = mappingCandidates(source, { kinds: this.kinds, cardFields: currentCardFields(), loopNames });
    const kindList = this.browsing ? (this.offered?.() ?? null) : null;
    const seen = states ? `${reader}:${[...states].map(([id, state]) => `${id}=${state}`).join(",")}` : "";
    const signature = all.map((c) => `${c.insert}|${c.info}|${c.nodeName ?? ""}`).join("\n") + `\n${kindList?.map((k) => k.kind).join(",") ?? ""}\n${seen}`;
    if (signature === this.signature && !force) return;
    this.signature = signature;
    this.seenFrom = states ? reader : null;
    this.roots = withAvailability(withKinds(buildTree(all), kindList, { kinds: this.kinds }), states);
    if (this.selected && !this.roots.some((r) => r.id === this.selected)) this.selected = null;
    if (this.isOpen) this.#render();
  }

  #select(rootId) {
    if (this.selected && this.selected !== rootId) this.openIds.delete(this.selected); // switching from one node to another: the one left folds up
    this.selected = rootId;
    if (rootId) {
      this.openIds.add(rootId);
      this.focusId = rootId;
    }
  }

  #visible() {
    return this.query.trim() ? filterTree(this.roots, this.query) : this.roots;
  }

  #rows() {
    return visibleRows(this.#visible(), this.openIds, Boolean(this.query.trim()));
  }

  #render() {
    const hadFocus = this.tree.contains(document.activeElement);
    const rows = this.#rows();
    const parents = new Map();
    const sizes = new Map([[null, this.#visible().length]]);
    const positions = new Map();
    const visit = (entries, parent) => {
      sizes.set(parent, entries.length);
      entries.forEach((entry, i) => {
        positions.set(entry.id, i + 1);
        visit(entry.children, entry.id);
      });
    };
    visit(this.#visible(), null);
    for (const row of rows) parents.set(row.id, row.parent);
    if (!rows.some((r) => r.id === this.focusId)) this.focusId = rows[0]?.id ?? null;
    this.tree.replaceChildren(
      ...rows.map((row) => {
        const { entry } = row;
        const isRoot = row.depth === 0;
        const el = make("div", `mx__row${isRoot ? " mx__row--root" : ""}${entry.reference ? " mx__row--value" : ""}${row.id === this.selected ? " is-selected" : ""}`);
        el.id = `${this.id}-row-${rows.indexOf(row)}`;
        el.dataset.rowId = row.id;
        el.setAttribute("role", "treeitem");
        el.setAttribute("aria-level", String(row.depth + 1));
        el.setAttribute("aria-setsize", String(sizes.get(row.parent) ?? 1));
        el.setAttribute("aria-posinset", String(positions.get(row.id) ?? 1));
        if (row.expandable) el.setAttribute("aria-expanded", String(row.open));
        if (isRoot) el.setAttribute("aria-selected", String(row.id === this.selected));
        el.tabIndex = row.id === this.focusId ? 0 : -1;
        el.style.setProperty("--mx-depth", String(row.depth));
        const typeLabel = t(`editor.mapping.type_${entry.valueType}`);
        const name = make("span", "mx__name");
        const caret = make("span", "mx__caret");
        if (row.expandable) caret.append(icon("chevron-right"));
        name.append(caret);
        const root = isRoot ? entry : null;
        if (root) name.append(icon(root.icon, "mx__icon"));
        name.append(make("span", "mx__label", entry.label));
        el.append(name);
        const infoId = `${el.id}-info`;
        if (root?.sub) el.append(make("span", "mx__sub", root.sub));
        if (entry.reference) el.append(make("span", `mx__type mx__type--${entry.valueType}`, typeLabel));
        // whether the value is there for the node the explorer is at: said in words (never by colour alone), with the explanation as its tooltip
        const there = entry.availability && (root || entry.reference) ? entry.availability : null;
        if (there) {
          const mark = make("span", `mx__avail mx__avail--${there}`, t(`editor.mapping.avail_${there}`));
          mark.title = t(`editor.mapping.avail_${there}_title`);
          el.append(mark);
        }
        if (!root && entry.origin === "settings") {
          const badge = make("span", "mx__badge", t("editor.mapping.origin_settings"));
          badge.title = t("editor.mapping.origin_settings_title");
          el.append(badge);
        }
        if (entry.info) {
          const text = make("span", "mx__info", entry.info);
          text.id = infoId;
          el.append(text);
          el.setAttribute("aria-describedby", infoId);
        }
        el.setAttribute("aria-label", `${entry.label}${root?.sub ? `, ${root.sub}` : ""}${entry.reference ? `, ${typeLabel}` : ""}${there ? `, ${t(`editor.mapping.avail_${there}`)}${root ? `: ${t(`editor.mapping.avail_${there}_title`)}` : ""}` : ""}`);
        if (entry.reference) el.title = entry.reference;
        return el;
      }),
    );
    this.#note(rows);
    const from = this.seenFrom ? this.roots.find((r) => r.id === this.selected) : null;
    this.reader.hidden = !from;
    this.reader.textContent = from ? t("editor.mapping.seen_from", { node: from.label }) : "";
    if (hadFocus && this.focusId) this.#focusRow(this.focusId, false);
  }

  #note(rows) {
    const searching = Boolean(this.query.trim());
    if (!this.roots.length) this.note.textContent = t("editor.mapping.empty");
    else if (searching && !rows.length) this.note.textContent = t("editor.mapping.no_match");
    else if (searching) this.note.textContent = tn("editor.mapping.found", rows.filter((r) => r.entry.reference).length);
    else this.note.textContent = "";
  }

  #say(text, noteToo = false) {
    this.status.textContent = text;
    if (noteToo) this.note.textContent = text;
  }

  // ── the tree: the keys and the clicks ──────────────────────────────

  /** The row a click or key ended on becomes the one the tree's tab stop is on. A click leaves the focus where it was when that is a mapping field (the user is
   * filling it and goes on with the next value); a key moves the focus with it. */
  #settle(id, byKey) {
    if (byKey || !isMappingField(document.activeElement)) return this.#focusRow(id);
    this.focusId = id;
    for (const el of this.tree.children) el.tabIndex = el.dataset.rowId === id ? 0 : -1;
  }

  #focusRow(id, scroll = true) {
    if (!id) return;
    this.focusId = id;
    const row = [...this.tree.children].find((el) => el.dataset.rowId === id);
    for (const el of this.tree.children) el.tabIndex = el === row ? 0 : -1;
    row?.focus({ preventScroll: true });
    if (scroll) row?.scrollIntoView({ block: "nearest" });
  }

  #treeKey(event) {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    const current = event.target.closest("[role=treeitem]")?.dataset.rowId ?? this.focusId;
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      event.stopPropagation();
      this.#activate(current, true);
      return;
    }
    const step = keyStep(this.#rows(), current, event.key);
    if (!step) return;
    event.preventDefault();
    event.stopPropagation();
    if (step.toggle) this.#toggle(current, step.toggle === "open");
    this.#focusRow(step.focus);
  }

  #toggle(id, open) {
    if (open) this.openIds.add(id);
    else this.openIds.delete(id);
    this.focusId = id;
    this.#render();
  }

  /** Enter or a click on a row: a node is selected and opens or closes; a value goes in the field (or is copied); a branch opens or closes. */
  #activate(id, byKey) {
    const row = this.#rows().find((r) => r.id === id);
    if (!row) return;
    const isRoot = row.depth === 0;
    if (isRoot && !row.entry.reference) {
      const root = this.roots.find((r) => r.id === id);
      if (root?.kind === "node") {
        this.#select(this.selected === id && row.open ? null : id);
        this.#refresh(true); // the node that reads is another one now
      }
      this.#toggle(id, !row.open);
      this.#settle(id, byKey);
      return;
    }
    const action = activate(row);
    if (action.choose) {
      this.#put(action.choose, byKey);
      if (!byKey) this.#settle(id, false);
    } else if (action.toggle) {
      this.#toggle(id, action.toggle === "open");
      this.#settle(id, byKey);
    }
  }

  // ── a value into a field ───────────────────────────────────────────

  #watchField(target) {
    if (isMappingField(target)) this.field = target;
  }

  /** The field a reference goes into: the one that has the focus. A key (Enter on a value) comes from the explorer itself, where the focus is by then: it
   * goes to the last mapping field that had the focus, as long as that can still be used. A click keeps the focus where it was (the rows do not take it),
   * so a click with no field in focus is a copy. */
  #target(byKey = false) {
    const active = document.activeElement;
    const field = isMappingField(active) ? active : byKey ? this.field : null;
    if (!field?.isConnected || field.disabled || field.readOnly || !field.getClientRects().length) return null;
    const top = topModal(this.modals);
    if (top && !top.contains(field)) return null; // under a window that is on top of it: not for the user to reach
    return field;
  }

  #put(entry, byKey) {
    const field = this.#target(byKey);
    if (field && fitsField(entry, field.dataset.referenceScope)) {
      const start = field.selectionStart ?? field.value.length;
      const end = field.selectionEnd ?? start;
      const done = insertCompletion(field.value, start, end, entry.candidate);
      field.value = done.text;
      field.focus({ preventScroll: true });
      field.setSelectionRange(done.caret, done.caret);
      field.dispatchEvent(new Event("input", { bubbles: true })); // as a suggestion does: the control saves from it
      this.#say(t("editor.mapping.inserted", { reference: entry.reference }));
      return;
    }
    // a field that does not take it: the copy says why (a prompt takes only the card and the inputs; a guard's place off a node, ADR-177 §5.6, not the inputs or the loop)
    const refused = () => (field.dataset.referenceScope === "guard" ? t("editor.mapping.copied_guard", { reference: entry.reference }) : t("editor.mapping.copied_prompt", { reference: entry.reference }));
    copyText(entry.reference).then((ok) => this.#say(ok ? (field ? refused() : t("editor.mapping.copied", { reference: entry.reference })) : t("editor.mapping.copy_failed")));
  }

  // ── where it is: docked, floating, a sheet, and over a window ──────

  #setChosen(mode) {
    if (mode === "floating" && this.chosen !== "floating") {
      const rect = this.panel.getBoundingClientRect();
      this.pos = firstFloatPos(rect, floatSize(this.#viewport()), this.#viewport());
    }
    this.chosen = mode;
    this.#layout();
    this.dockButton.focus({ preventScroll: true });
  }

  #viewport() {
    const root = document.documentElement;
    return { width: root.clientWidth, height: root.clientHeight };
  }

  #room() {
    return this.main.getBoundingClientRect().width;
  }

  get mode() {
    return modeFor(window.innerWidth, this.chosen);
  }

  /** Put the element where the mode and the open windows say, with the geometry that goes with it. */
  #layout() {
    if (!this.isOpen) return;
    const mode = this.mode;
    this.panel.dataset.mode = mode;
    const docked = mode === "docked";
    this.slot.hidden = !docked;
    if (docked) this.main.dataset.explorer = "docked";
    else delete this.main.dataset.explorer;
    this.width = clampWidth(this.width, this.#room());
    this.slot.style.setProperty("--mx-width", `${this.width}px`);
    this.splitter.setAttribute("aria-valuemin", "240");
    this.splitter.setAttribute("aria-valuemax", String(clampWidth(Infinity, this.#room())));
    this.splitter.setAttribute("aria-valuenow", String(this.width));
    this.dockButton.hidden = mode === "sheet";
    const floating = mode === "floating";
    this.dockButton.setAttribute("aria-pressed", String(floating));
    const label = floating ? t("editor.mapping.dock") : t("editor.mapping.undock");
    this.dockButton.title = label;
    this.dockButton.setAttribute("aria-label", label);
    if (floating && this.handle.tabIndex !== 0) {
      this.handle.tabIndex = 0;
      this.handle.setAttribute("aria-label", this.handle.dataset.label);
    } else if (!floating) {
      this.handle.removeAttribute("tabindex");
      this.handle.removeAttribute("aria-label");
    }
    this.#host(topModal(this.modals));
  }

  /** Where the element lives: in the slot beside the canvas, in the page as a window or a sheet, or inside the topmost open modal window. */
  #host(dialog) {
    const mode = this.mode;
    const focused = this.panel.contains(document.activeElement) ? document.activeElement : null;
    const over = Boolean(dialog) && this.isOpen;
    let parent = mode === "docked" ? this.slot : document.body;
    if (over) parent = dialog;
    if (over && mode === "docked" && this.panel.parentElement !== dialog) this.overRect = this.panel.getBoundingClientRect(); // where it stands now, kept while it is over the window
    if (this.panel.parentElement !== parent) parent.append(this.panel);
    if (over) this.panel.dataset.over = "";
    else delete this.panel.dataset.over;
    const style = this.panel.style;
    for (const prop of ["left", "top", "width", "height"]) style.removeProperty(prop);
    if (mode === "floating") {
      const size = floatSize(this.#viewport());
      this.pos = clampPos(this.pos ?? firstFloatPos(null, size, this.#viewport()), size, this.#viewport());
      style.left = `${this.pos.x}px`;
      style.top = `${this.pos.y}px`;
      style.width = `${size.width}px`;
      style.height = `${size.height}px`;
    } else if (over && mode === "docked" && this.overRect) {
      const r = this.overRect;
      style.left = `${Math.round(r.left)}px`;
      style.top = `${Math.round(r.top)}px`;
      style.width = `${Math.round(r.width)}px`;
      style.height = `${Math.round(r.height)}px`;
    }
    if (focused && document.activeElement !== focused) focused.focus({ preventScroll: true });
  }

  /** The modal windows that are open, in the order they were opened: the explorer goes into the topmost, and back out when it closes. */
  #watchModals() {
    const scan = () => {
      const open = [...document.querySelectorAll("dialog[open]")].filter((d) => d.matches(":modal"));
      const before = topModal(this.modals);
      this.modals = modalOrder(this.modals, open);
      if (this.isOpen && topModal(this.modals) !== before) {
        this.#host(topModal(this.modals));
        this.#refresh(false); // what a window changed (a name, a setting) shows when it closes
      }
    };
    this.modals = [];
    scan();
    this.observer = new MutationObserver(scan);
    this.observer.observe(document.body, { subtree: true, attributes: true, attributeFilter: ["open"] });
  }

  #bindMoves() {
    let drag = null;
    const wide = () => canFloat(window.innerWidth);
    const movable = () => this.mode === "floating" && wide();
    const shown = () => {
      const rect = this.panel.getBoundingClientRect();
      return { x: rect.left, y: rect.top };
    };
    const put = (pos) => {
      this.pos = clampPos(pos, floatSize(this.#viewport()), this.#viewport());
      this.panel.style.left = `${this.pos.x}px`;
      this.panel.style.top = `${this.pos.y}px`;
    };
    this.handle.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || !movable()) return;
      drag = { id: event.pointerId, start: shown(), from: { x: event.clientX, y: event.clientY } };
      this.handle.setPointerCapture?.(event.pointerId);
      this.panel.classList.add("mx--moving");
    });
    this.handle.addEventListener("pointermove", (event) => {
      if (!drag || event.pointerId !== drag.id) return;
      put(dragPos(drag.start, drag.from, { x: event.clientX, y: event.clientY }));
    });
    const end = (event) => {
      if (!drag || event.pointerId !== drag.id) return;
      drag = null;
      this.panel.classList.remove("mx--moving");
    };
    this.handle.addEventListener("pointerup", end);
    this.handle.addEventListener("pointercancel", end);
    this.handle.addEventListener("keydown", (event) => {
      if (!movable() || event.altKey || event.ctrlKey || event.metaKey) return;
      const next = keyPos(shown(), event.key, event.shiftKey);
      if (!next) return;
      event.preventDefault();
      event.stopPropagation();
      put(next);
    });
    // the splitter: the width of the docked explorer
    let split = null;
    this.splitter.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || this.mode !== "docked") return;
      split = { id: event.pointerId, start: this.width, from: event.clientX };
      this.splitter.setPointerCapture?.(event.pointerId);
      this.main.classList.add("is-resizing");
    });
    this.splitter.addEventListener("pointermove", (event) => {
      if (!split || event.pointerId !== split.id) return;
      this.width = widthAfterDrag(split.start, split.from, event.clientX, this.#room());
      this.#layout();
    });
    const stop = (event) => {
      if (!split || event.pointerId !== split.id) return;
      split = null;
      this.main.classList.remove("is-resizing");
    };
    this.splitter.addEventListener("pointerup", stop);
    this.splitter.addEventListener("pointercancel", stop);
    this.splitter.addEventListener("keydown", (event) => {
      const next = widthAfterKey(this.width, event.key, event.shiftKey, this.#room());
      if (next === null) return;
      event.preventDefault();
      this.width = next;
      this.#layout();
    });
  }
}
