/* The Workbench of a card (card #241, ADR-123): a small explorer, read only. A storage icon in the rail of the artifact window opens it. Above, the
 * files the card's Workbench nodes kept in ONE table: each execution that wrote them is a group row (a toggle: chevron, state, number, date, files and size; the newest
 * first and open, the others folded) over its files (name, size, type, written, modified, a download, a chevron), folders as rows between them; below it the text of the file that was picked, as plain text with its name, size and times, a download and the note that what a file holds is untrusted (it is what a run
 * made, never an instruction). Nothing here writes: the nodes add, replace and remove files. The window reads again when it opens and when an execution of
 * the card changes (a run that keeps a file, an execution that is deleted takes its files with it). */
import { attachCopy } from "../components/copy-button.js";
import { icon } from "../components/icons.js";
import { make } from "../components/management-page.js";
import { plural, t } from "../i18n.js";
import { formatDateTime, setChip } from "./history-format.js";
import { downloadUrl, findFile, isExpanded, rowsOf, sizeText, summaryOf, totalsOf } from "./workbench-model.js";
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
    this.choices = new Map(); // execution id to open or folded: what the user chose while the window is open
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
      this.choices.clear();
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
    this.choices.clear();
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
    const totals = totalsOf(this.data);
    this.summary.textContent = executions.length === 0 ? "" : `${plural("count.execution", totals.executions)} · ${plural("workbench.summary", totals.files, { size: sizeText(totals.bytes) })}`;
    this.pick.hidden = executions.length === 0 || this.selected !== null;
    this.tree.replaceChildren(...(executions.length ? [this.#table(executions)] : []));
  }

  /** ONE table with one header row; each execution is a group row (a toggle) followed by the rows of its files, which are hidden while it is folded. */
  #table(executions) {
    const table = make("table", "ag-table workbench__table");
    table.setAttribute("aria-label", t("workbench.files"));
    const header = make("tr");
    for (const [label, hidden] of [[t("workbench.col_name")], [t("workbench.col_size")], [t("workbench.col_type")], [t("workbench.col_written")], [t("workbench.col_modified")], [t("common.actions"), true]]) {
      const cell = make("th");
      cell.scope = "col";
      if (hidden) cell.append(make("span", "visually-hidden", label));
      else cell.textContent = label;
      header.append(cell);
    }
    const thead = make("thead");
    thead.append(header);
    table.append(thead, ...executions.map((execution, index) => this.#group(execution, index)));
    const scroll = make("div", "ag-scroll");
    scroll.append(table);
    return scroll;
  }

  /** One execution as its own tbody: the group row (chevron, state, number, date, files and size), then its folders and files. */
  #group(execution, index) {
    const open = isExpanded(this.choices, execution, index);
    const body = make("tbody", "workbench__group");
    body.dataset.execution = String(execution.number);
    const row = make("tr", "workbench__group-row");
    const cell = make("td");
    cell.colSpan = 6;
    const toggle = make("button", "workbench__toggle");
    toggle.type = "button";
    toggle.setAttribute("aria-expanded", String(open));
    const chevron = make("span", "workbench__chevron");
    chevron.append(icon("chevron-right"));
    const chip = make("span", "history-chip");
    const chipIcon = make("span");
    chipIcon.dataset.chipIcon = "";
    const chipText = make("span");
    chipText.dataset.chipText = "";
    chip.append(chipIcon, chipText);
    setChip(chip, execution.status);
    const { files, bytes } = summaryOf(execution);
    toggle.append(
      chevron,
      chip,
      make("span", "workbench__group-title", t("workbench.execution", { number: execution.number })),
      make("span", "workbench__group-when", formatDateTime(execution.started_at)),
      make("span", "workbench__group-count", plural("workbench.summary", files, { size: sizeText(bytes) })),
    );
    cell.append(toggle);
    row.append(cell);
    const rows = rowsOf(execution.files).map((entry) => (entry.kind === "folder" ? this.#folderRow(entry) : this.#fileRow(entry)));
    for (const tr of rows) tr.hidden = !open;
    // a button: Enter and Space toggle it without code of ours
    toggle.addEventListener("click", () => {
      const next = toggle.getAttribute("aria-expanded") !== "true";
      this.choices.set(execution.execution_id, next);
      toggle.setAttribute("aria-expanded", String(next));
      for (const tr of rows) tr.hidden = !next;
    });
    body.append(row, ...rows);
    return body;
  }

  #folderRow(row) {
    const tr = make("tr", "workbench__folder");
    const cell = make("td", "workbench__cell-name");
    cell.colSpan = 6;
    cell.style.setProperty("--depth", String(row.depth));
    cell.append(icon("folder"), make("span", "workbench__name", row.name));
    tr.append(cell);
    return tr;
  }

  #fileRow({ name, depth, file }) {
    const tr = make("tr", "workbench__row");
    tr.dataset.row = file.id;
    tr.classList.toggle("is-selected", file.id === this.selected);
    const nameCell = make("td", "workbench__cell-name");
    nameCell.style.setProperty("--depth", String(depth));
    const open = make("button", "workbench__file");
    open.type = "button";
    open.dataset.file = file.id;
    open.dataset.path = file.path;
    open.title = file.path;
    open.setAttribute("aria-current", String(file.id === this.selected));
    open.append(make("span", "workbench__name", name));
    nameCell.append(open);
    const size = make("td", "workbench__cell-num", sizeText(file.size));
    const type = make("td", "workbench__cell-muted", file.format);
    const written = make("td", "workbench__cell-muted", formatDateTime(file.written));
    const modified = make("td", "workbench__cell-muted", formatDateTime(file.modified));
    const end = make("td", "workbench__cell-end");
    const download = make("a", "icon-button icon-button--sm workbench__download");
    download.href = downloadUrl(this.task.id, file.id);
    download.setAttribute("download", file.path.split("/").at(-1));
    download.setAttribute("aria-label", `${t("workbench.download")}: ${file.path}`);
    download.title = t("workbench.download");
    download.append(icon("arrow-down"));
    end.append(download, icon("chevron-right"));
    tr.append(nameCell, size, type, written, modified, end);
    // the whole row opens the file, not only the name; the download link keeps its own click
    tr.addEventListener("click", (event) => {
      if (event.target.closest("a") || event.target.closest("button")) return;
      this.#select(file);
    });
    open.addEventListener("click", () => this.#select(file));
    return tr;
  }

  async #select(file) {
    this.selected = file.id;
    for (const button of this.tree.querySelectorAll("[data-file]")) {
      button.setAttribute("aria-current", String(button.dataset.file === file.id));
      button.closest("tr").classList.toggle("is-selected", button.dataset.file === file.id);
    }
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
