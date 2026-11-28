/* The archived children of a card (ADR-095 add.1, add.2): a window with a long row (components/long-row.js, the row of the archive page) for each
 * archived card that has the card as its parent, the newest archived first: the title (cut with "…"), the number at the right, the lane it was
 * archived from and the day it was archived. A click on a row hands the card to the page, which shows the archive and opens the card there. The
 * menu of a row offers what can really be done with an archived card: open it, or take it out of the archive (it goes back where it came from).
 * The window keeps itself current while it is open (a card archived or taken out of the archive changes the list). */
import { longRow } from "../components/long-row.js";
import { t } from "../i18n.js";
import { formatDay } from "./history-format.js";
import { rowLabel } from "./grouping-model.js";
import { listArchivedChildren, unarchiveTask } from "./api.js";

export class ArchivedChildren {
  /**
   * @param {object} options
   * @param {import("../components/modal.js").Modal} options.modal
   * @param {(task: object, parent: object) => void} options.onPick a row was clicked: the archived card and the card that was asked about
   * @param {(status: string|null) => string|null} [options.laneHue] the hue of the dot of a lane, by the key the card was archived from
   * @param {(task: object) => void} [options.onRestored] a card was taken out of the archive from here (the board takes it in)
   * @param {(message: string) => void} [options.onError]
   */
  constructor({ modal, onPick, laneHue = () => null, onRestored = () => {}, onError = () => {} }) {
    this.modal = modal;
    this.onPick = onPick;
    this.laneHue = laneHue;
    this.onRestored = onRestored;
    this.onError = onError;
    this.parent = null;
    this.refresh = 0;
    this.token = 0;
    const root = modal.dialog;
    this.title = root.querySelector(".modal__title");
    this.list = root.querySelector("[data-archived-list]");
    this.empty = root.querySelector("[data-archived-empty]");
    this.error = root.querySelector("[data-archived-error]");
    root.addEventListener("close", () => {
      this.parent = null;
      clearTimeout(this.refresh);
    });
  }

  /** Open the window for the archived children of a card. */
  async open(parent) {
    this.parent = parent;
    this.title.textContent = t("archived_children.title", { label: rowLabel(parent) });
    this.list.replaceChildren();
    this.empty.hidden = true;
    this.error.hidden = true;
    if (!this.modal.isOpen) this.modal.open();
    await this.load();
  }

  get isOpen() {
    return this.modal.isOpen && this.parent !== null;
  }

  close() {
    if (this.modal.isOpen) this.modal.close();
  }

  async load() {
    const parent = this.parent;
    if (!parent) return;
    const token = ++this.token;
    try {
      const tasks = await listArchivedChildren(parent.id);
      if (token !== this.token || this.parent?.id !== parent.id) return; // a newer answer or another card
      this.error.hidden = true;
      this.list.replaceChildren(...tasks.map((task) => this.#row(task)));
      this.empty.hidden = tasks.length > 0;
    } catch {
      if (token === this.token) this.error.hidden = false;
    }
  }

  /** A card was archived, restored or deleted somewhere: the list is read again (once for a burst of events). */
  handleEvent(type) {
    if (!this.isOpen || !["board.updated", "board.resync", "task.updated", "task.deleted"].includes(type)) return;
    clearTimeout(this.refresh);
    this.refresh = setTimeout(() => this.load(), 200);
  }

  #row(task) {
    const pick = () => this.parent && this.onPick(task, this.parent);
    const lane = task.archived_from_lane ?? t("archived_children.lane_unknown");
    return longRow({
      title: task.title,
      number: task.number,
      lane,
      laneHue: this.laneHue(task.archived_from_status),
      laneTitle: t("archived_children.lane_title", { lane }),
      note: task.archived_at ? formatDay(task.archived_at) : null,
      bordered: true,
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
      await this.load();
    } catch {
      this.onError(t("archived_children.restore_failed"));
    }
  }
}
