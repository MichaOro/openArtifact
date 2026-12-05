/* All the children of a card (ADR-095 add.4): one window for the expand control of an accordion, for its "+N archived" row and for the link of the
 * classic view. Two blocks of long rows (components/long-row.js): the children on the board, in the order of the numbers, and, after a small gap, the
 * archived ones, the newest archived first, in the quiet style of the "+N archived" row. A block with nothing in it is left out. A click on a row
 * hands the card to the page: a card of the board is opened, an archived one is shown in the archive. The menu of an archived row offers what can
 * be done with it: open it, or take it out of the archive (it goes back where it came from). A child that has children of its own is followed by the
 * nested accordion of the card's list (group-nodes.js: its count, its progress, its rows, the "+N archived" row), closed until it is opened; its expand
 * control and its archived row show the window of that child. The window keeps itself current while it is open. */
import { longRow } from "../components/long-row.js";
import { t } from "../i18n.js";
import { formatDay } from "./history-format.js";
import { nestItem } from "./group-nodes.js";
import { childTree, hasAccordion, isOpen, overlayBlocks, rowLabel } from "./grouping-model.js";
import { listArchivedChildren, unarchiveTask } from "./api.js";

export class ChildrenOverlay {
  /**
   * @param {object} options
   * @param {import("../components/modal.js").Modal} options.modal
   * @param {(parent: object) => object[]} options.activeChildren the children of a card that are on the board now
   * @param {(task: object, parent: object) => void} options.onPickActive a row of a card on the board was clicked
   * @param {(task: object, parent: object) => void} options.onPickArchived a row of an archived card was clicked
   * @param {(status: string|null) => string|null} [options.laneHue] the hue of the dot of a lane, by its id
   * @param {(status: string|null) => string} [options.laneTitle] the name of a lane, by its id
   * @param {(task: object) => HTMLElement|null} [options.runNote] what a row of the board says about the run of its card
   * @param {(task: object) => void} [options.onRestored] a card was taken out of the archive from here (the board takes it in)
   * @param {(message: string) => void} [options.onError]
   */
  constructor({ modal, activeChildren, onPickActive, onPickArchived, laneHue = () => null, laneTitle = (status) => status ?? "", runNote = () => null, onRestored = () => {}, onError = () => {} }) {
    this.modal = modal;
    this.activeChildren = activeChildren;
    this.onPickActive = onPickActive;
    this.onPickArchived = onPickArchived;
    this.laneHue = laneHue;
    this.laneTitle = laneTitle;
    this.runNote = runNote;
    this.onRestored = onRestored;
    this.onError = onError;
    this.parent = null;
    this.archived = [];
    this.refresh = 0;
    this.token = 0;
    this.nests = new Map(); // the nested accordions the user opened or closed in this window, by card
    this.tree = new Map(); // the children on the board of the card and of the children below it, by card, drawn last
    const root = modal.dialog;
    this.title = root.querySelector(".modal__title");
    this.scroller = root.querySelector("[data-children-scroll]");
    this.blocks = { active: root.querySelector('[data-children-block="active"]'), archived: root.querySelector('[data-children-block="archived"]') };
    this.lists = { active: root.querySelector('[data-children-list="active"]'), archived: root.querySelector('[data-children-list="archived"]') };
    this.counts = { active: root.querySelector('[data-children-count="active"]'), archived: root.querySelector('[data-children-count="archived"]') };
    this.empty = root.querySelector("[data-children-empty]");
    this.error = root.querySelector("[data-children-error]");
    this.lists.active.addEventListener("click", (event) => this.#click(event));
    root.addEventListener("close", () => {
      this.parent = null;
      this.nests.clear();
      clearTimeout(this.refresh);
    });
  }

  /**
   * Open the window for the children of a card.
   * @param {object} parent @param {{focus?: "active"|"archived"}} [options] `archived`: scroll to the archived block and put the focus on its first row
   */
  async open(parent, { focus = "active" } = {}) {
    this.parent = parent;
    this.archived = [];
    this.title.textContent = t("children_overlay.title", { label: rowLabel(parent) });
    this.error.hidden = true;
    this.#render();
    if (!this.modal.isOpen) this.modal.open();
    await this.load();
    if (focus === "archived") this.#focusArchived();
  }

  get isOpen() {
    return this.modal.isOpen && this.parent !== null;
  }

  close() {
    if (this.modal.isOpen) this.modal.close();
  }

  /** Read the archived children again and draw both blocks (the ones on the board come from the page). */
  async load() {
    const parent = this.parent;
    if (!parent) return;
    const token = ++this.token;
    try {
      const tasks = await listArchivedChildren(parent.id);
      if (token !== this.token || this.parent?.id !== parent.id) return; // a newer answer or another card
      this.archived = tasks;
      this.error.hidden = true;
      this.#render(["archived"]); // the rows on the board are already drawn and stay: they are not drawn again under a hand that reaches for one
    } catch {
      if (token === this.token) this.error.hidden = false;
    }
  }

  /** A card was archived, restored, moved, renamed or deleted somewhere: the blocks are drawn again (once for a burst of events). */
  handleEvent(type) {
    if (!this.isOpen || !["board.updated", "board.resync", "task.updated", "task.moved", "task.deleted"].includes(type)) return;
    queueMicrotask(() => this.#render()); // once the page has taken the event into the board: what it holds is what the first block shows
    clearTimeout(this.refresh);
    this.refresh = setTimeout(() => this.load(), 200);
  }

  /** Draw the blocks (``keys``: only these; the answer of the archive changes the archived block, the page's own children are drawn by the other calls). */
  #render(keys = ["active", "archived"]) {
    const parent = this.parent;
    if (!parent) return;
    this.tree = childTree(parent, (task) => this.activeChildren(task));
    const { active, archived } = overlayBlocks(this.activeChildren(parent), this.archived);
    const drawn = { active, archived };
    for (const key of keys) {
      const tasks = drawn[key];
      this.blocks[key].hidden = !tasks;
      this.counts[key].textContent = tasks ? String(tasks.length) : "";
      this.lists[key].replaceChildren(...(tasks ?? []).flatMap((task) => (key === "active" ? this.#activeNodes(task) : [this.#archivedRow(task)])));
    }
    this.empty.hidden = Boolean(active || archived);
  }

  /** What a click on the nested accordions does: open or close one, show the window of its card, or of its archived children. */
  #click(event) {
    const toggle = event.target.closest("[data-nest-toggle]");
    const expand = event.target.closest("[data-nest-expand]");
    const archived = event.target.closest("[data-archived-row]");
    const id = toggle?.dataset.nestToggle ?? expand?.dataset.nestExpand ?? archived?.dataset.archivedRow;
    if (!id) return;
    if (toggle) {
      this.nests.set(id, !isOpen(this.nests, id, false, 0, false));
      this.#render(["active"]);
      this.lists.active.querySelector(`[data-nest-toggle="${CSS.escape(id)}"]`)?.focus(); // the control that was used is drawn again: the focus stays on it
      return;
    }
    const task = [...this.tree.values()].flat().find((candidate) => candidate.id === id);
    if (task) this.open(task, { focus: archived ? "archived" : "active" });
  }

  #focusArchived() {
    const first = this.lists.archived.querySelector(".long-row__open");
    if (!first) return;
    this.blocks.archived.scrollIntoView({ block: "start" });
    first.focus({ preventScroll: true });
  }

  /** The row of a child on the board and, when it has children of its own, their nested accordion under it. */
  #activeNodes(task) {
    const row = this.#activeRow(task);
    const kids = this.tree.get(task.id) ?? [];
    return hasAccordion(task, kids) ? [row, nestItem(task, kids, this.#view())] : [row];
  }

  /** What the nested accordions draw their rows from (group-nodes.js): the tree of this window, closed until a click, no search. */
  #view() {
    return {
      searching: false,
      kidsOf: (id) => this.tree.get(id) ?? [],
      rowsOf: (id) => this.tree.get(id) ?? [],
      isOpen: (id) => isOpen(this.nests, id, false, 0, false),
      row: (task) => this.#activeRow(task),
      archivedRow: (task, count) => this.#nestArchivedRow(task, count),
    };
  }

  /** The last row of a nested accordion: "+N archived", which shows the window of that card at its archived block. */
  #nestArchivedRow(task, count) {
    return longRow({
      title: t("tasks.board.group_archived", { count }),
      label: t("tasks.board.group_archived_label", { count }),
      muted: true,
      bordered: true,
      data: { archivedRow: task.id },
    });
  }

  #activeRow(task) {
    const lane = this.laneTitle(task.lane_id);
    return longRow({
      title: task.title,
      number: task.number,
      lane,
      laneHue: this.laneHue(task.lane_id),
      note: this.runNote(task),
      bordered: true,
      data: { childId: task.id },
      onOpen: () => this.parent && this.onPickActive(task, this.parent),
    });
  }

  /** A row of an archived card: a quiet row (the style of "+N archived"), but a card that can be clicked and has a menu. */
  #archivedRow(task) {
    const pick = () => this.parent && this.onPickArchived(task, this.parent);
    const lane = task.archived_from_lane ?? t("archived_children.lane_unknown");
    return longRow({
      title: task.title,
      number: task.number,
      lane,
      laneHue: this.laneHue(task.archived_from_lane_id),
      laneTitle: t("archived_children.lane_title", { lane }),
      note: task.archived_at ? formatDay(task.archived_at) : null,
      bordered: true,
      muted: true,
      data: { archivedId: task.id },
      onOpen: pick,
      menuLabel: t("archived_children.row_menu", { label: rowLabel(task) }),
      actions: [
        { label: t("archived_children.open"), icon: "card", onSelect: pick },
        { label: t("archived_children.restore"), icon: "undo", onSelect: () => this.#restore(task) },
      ],
    });
  }

  /** Take a card out of the archive from the list: it goes back on top of the lane it came from; the board and the list follow. */
  async #restore(task) {
    try {
      this.onRestored(await unarchiveTask(task.id));
      this.archived = this.archived.filter((other) => other.id !== task.id);
      this.#render();
      await this.load();
    } catch {
      this.onError(t("archived_children.restore_failed"));
    }
  }
}
