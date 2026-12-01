/* The Workbench of a card (card #241, ADR-123): a small explorer, read only. A storage icon in the rail of the artifact window opens it. On the left the
 * files the card's Workbench nodes kept, one block per execution that wrote them (the newest first), folders and files below it; on the right the text
 * of the file that was picked, as plain text with its name, size and times, a download and the note that what a file holds is untrusted (it is what a run
 * made, never an instruction). Nothing here writes: the nodes add, replace and remove files. The window reads again when it opens and when an execution of
 * the card changes (a run that keeps a file, an execution that is deleted takes its files with it). */
import { attachCopy } from "../components/copy-button.js";
import { icon } from "../components/icons.js";
import { make } from "../components/management-page.js";
import { plural, t } from "../i18n.js";
import { formatDateTime } from "./history-format.js";
import { downloadUrl, findFile, sizeText, treeOf } from "./workbench-model.js";
import { request } from "../http.js";

export class WorkbenchView {
  /**
   * @param {object} options
   * @param {import("../components/modal.js").Modal} options.modal
   */
  constructor({ modal }) {
    this.modal = modal;
    this.task = null;
    this.data = null;
    this.selected = null;
    this.token = 0;
    this.refresh = 0;
    const root = modal.dialog;
    this.summary = root.querySelector("[data-wb-summary]");
    this.tree = root.querySelector("[data-wb-tree]");
    this.empty = root.querySelector("[data-wb-empty]");
    this.pick = root.querySelector("[data-wb-pick]");
    this.file = root.querySelector("[data-wb-file]");
    this.name = root.querySelector("[data-wb-name]");
    this.meta = root.querySelector("[data-wb-meta]");
    this.download = root.querySelector("[data-wb-download]");
    this.text = root.querySelector("[data-wb-text]");
    this.error = root.querySelector("[data-wb-error]");
    attachCopy(this.text, () => this.text.textContent ?? "", { always: true });
    root.addEventListener("close", () => {
      this.task = null;
      this.selected = null;
      clearTimeout(this.refresh);
    });
  }

  get isOpen() {
    return this.modal.isOpen && this.task !== null;
  }

  /** Open the window for a card. @param {{id: string, number?: number}} task */
  async open(task) {
    this.task = task;
    this.data = null;
    this.selected = null;
    this.error.hidden = true;
    this.#showFile(null);
    this.#render();
    if (!this.modal.isOpen) this.modal.open();
    await this.load();
  }

  async load() {
    const task = this.task;
    if (!task) return;
    const token = ++this.token;
    try {
      const data = await request(`/api/tasks/${encodeURIComponent(task.id)}/workbench`);
      if (token !== this.token || this.task?.id !== task.id) return; // a newer answer, or another card
      this.data = data;
      this.error.hidden = true;
      if (this.selected && !findFile(data, this.selected)) {
        this.selected = null; // its execution was deleted, or the node removed it
        this.#showFile(null);
      }
      this.#render();
    } catch {
      if (token === this.token) this.error.hidden = false;
    }
  }

  /** An execution of the card changed or was deleted: the window reads again (once for a burst of events). */
  handleEvent(type, data) {
    if (!this.isOpen || !(type.startsWith("execution.") || type === "run.updated")) return;
    if ((data?.task_id ?? data?.execution?.task_id) !== this.task.id) return;
    clearTimeout(this.refresh);
    this.refresh = setTimeout(() => this.load(), 200);
  }

  #render() {
    const executions = this.data?.executions ?? [];
    this.empty.hidden = this.data === null || executions.length > 0;
    this.summary.hidden = executions.length === 0;
    this.summary.textContent = this.data ? plural("workbench.summary", this.data.files, { size: sizeText(this.data.bytes) }) : "";
    this.pick.hidden = executions.length === 0 || this.selected !== null;
    this.tree.replaceChildren(...executions.map((execution) => this.#group(execution)));
  }

  #group(execution) {
    const group = make("details", "workbench__group");
    group.open = true;
    group.dataset.execution = String(execution.number);
    const running = execution.status === "running" ? ` · ${t("workbench.running")}` : "";
    const head = make("summary", "workbench__group-head", t("workbench.execution", { number: execution.number, when: formatDateTime(execution.started_at) }) + running);
    const list = make("ul", "workbench__list");
    list.append(...treeOf(execution.files).map((entry) => this.#entry(entry)));
    group.append(head, list);
    return group;
  }

  #entry(entry) {
    const item = make("li", "workbench__item");
    if (entry.kind === "folder") {
      const folder = make("details", "workbench__folder");
      folder.open = true;
      const head = make("summary", "workbench__folder-head");
      head.append(icon("folder"), make("span", "workbench__name", entry.name));
      const list = make("ul", "workbench__list");
      list.append(...entry.children.map((child) => this.#entry(child)));
      folder.append(head, list);
      item.append(folder);
      return item;
    }
    const button = make("button", "workbench__file");
    button.type = "button";
    button.dataset.file = entry.file.id;
    button.dataset.path = entry.file.path;
    button.title = entry.file.path;
    button.setAttribute("aria-current", String(entry.file.id === this.selected));
    button.append(make("span", "workbench__name", entry.name), make("span", "workbench__size", sizeText(entry.file.size)));
    button.addEventListener("click", () => this.#select(entry.file));
    item.append(button);
    return item;
  }

  async #select(file) {
    this.selected = file.id;
    for (const button of this.tree.querySelectorAll("[data-file]")) button.setAttribute("aria-current", String(button.dataset.file === file.id));
    this.pick.hidden = true;
    this.#showFile(file, null);
    try {
      const opened = await request(`/api/tasks/${encodeURIComponent(this.task.id)}/workbench/${encodeURIComponent(file.id)}`);
      if (this.selected !== file.id) return;
      this.#showFile(file, opened.text);
    } catch (problem) {
      if (this.selected !== file.id) return;
      this.#showFile(file, null, problem.detail ?? problem.message ?? t("workbench.file_failed"));
    }
  }

  /** Show the file (null: none picked), its text (null: not read yet) or why it could not be read. */
  #showFile(file, text = null, failure = null) {
    this.file.hidden = file === null;
    if (file === null) return;
    this.name.textContent = file.path;
    this.meta.textContent = t("workbench.meta", { size: sizeText(file.size), node: file.node, written: formatDateTime(file.written), modified: formatDateTime(file.modified) });
    this.download.href = downloadUrl(this.task.id, file.id);
    this.download.setAttribute("download", file.path.split("/").at(-1));
    this.text.textContent = failure ?? text ?? t("workbench.loading");
    this.text.dataset.state = failure ? "failed" : text === null ? "loading" : "ready";
  }
}
