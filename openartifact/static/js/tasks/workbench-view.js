/* The Workbench of a card (card #241, ADR-123): a small explorer. A storage icon in the rail of the artifact window opens it. The user can do three things
 * in it: upload text files (card #368: the button *Upload*, or files dropped on the window; a taken name opens the dialog to rename, nothing is
 * overwritten), persist a file a run wrote, or every file of an execution (card #631, ADR-179: it leaves the execution for the group *Persisted* and
 * stays when the execution is deleted), and remove a file they uploaded or persisted (with a confirmation); the files of an execution can only be
 * read, downloaded and persisted. The actions of a file's row are one flexible icon list (copy link, download, persist, remove: only the active ones);
 * "Copy link" (card #578) copies a Markdown link to the file for a card's text or a comment, and `open(task, {file})` opens the window on one file. Above, the
 * files the card's Workbench nodes kept in ONE table: each execution that wrote them is a group row (a toggle: chevron, state, number, date, files and size; the newest
 * first and open, the others folded) over its files (name, size, type, written, modified, a download, a chevron), folders as rows between them; below it the text of the file that was picked, as plain text with its name, size and times, a download and the note that what a file holds is untrusted (it is what a run
 * made, never an instruction). Nothing here writes: the nodes add, replace and remove files. The window reads again when it opens and when an execution of
 * the card changes (a run that keeps a file, an execution that is deleted takes its files with it). */
import { attachCopy, CopyButton } from "../components/copy-button.js";
import { IconList } from "../components/icon-list.js";
import { defineVariant } from "../components/icon-list-model.js";
import { icon } from "../components/icons.js";
import { make } from "../components/management-page.js";
import { workbenchMarkdownLink } from "../components/workbench-link-model.js";
import { plural, t } from "../i18n.js";
import { formatDateTime, setChip } from "./history-format.js";
import {
  canPersist,
  downloadUrl,
  FILE_ORDER,
  fileActions,
  findFile,
  groupOf,
  isEmpty,
  isExpanded,
  isNameTaken,
  nameToOffer,
  originOf,
  PERSISTED_GROUP,
  persistedExpanded,
  persistExecutionUrl,
  persistUrl,
  removeUrl,
  rowsOf,
  sizeText,
  summaryOf,
  totalsOf,
  UPLOAD_CLIENT_MAX,
  UPLOAD_GROUP,
  uploadBody,
  uploadsExpanded,
  uploadUrl,
  workbenchUrl,
} from "./workbench-model.js";
import { request } from "../http.js";

/** The actions at the right of a file's row: a variant of the flexible icon list (fixed order, only the active ones, no gaps, anchored at the right). */
export const FILE_TOOLS = defineVariant({
  name: "workbench file",
  allow: Object.keys(FILE_ORDER),
  order: FILE_ORDER,
  inactive: "detach",
  attrs: { key: "fileTool", order: "fileOrder" },
});

export class WorkbenchView {
  /**
   * @param {object} options
   * @param {import("../components/modal.js").Modal} options.modal
   * @param {import("../components/form-dialog.js").FormDialog} [options.rename] the dialog that asks for another name when one is taken
   * @param {import("../components/confirm-dialog.js").ConfirmDialog} [options.confirm] the question before an uploaded or persisted file is removed
   */
  constructor({ modal, rename = null, confirm = null }) {
    this.modal = modal;
    this.renameDialog = rename;
    this.confirmDialog = confirm;
    this.uploading = false;
    this.persisting = false;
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
    /** "Copy link" of the open file, beside its Download (card #578). */
    this.copyLink = this.#linkButton(() => this.#openFile(), t("workbench.copy_link"));
    this.download.before(this.copyLink.status, this.copyLink.element);
    this.text = root.querySelector("[data-wb-text]");
    this.error = root.querySelector("[data-wb-error]");
    this.uploadError = root.querySelector("[data-wb-upload-error]");
    this.uploadButton = root.querySelector("[data-wb-upload]");
    this.input = root.querySelector("[data-wb-input]");
    this.dropZone = root.querySelector("[data-wb-drop]");
    this.uploadButton.addEventListener("click", () => this.input.click());
    this.input.addEventListener("change", () => {
      const files = [...this.input.files];
      this.input.value = ""; // the same file can be picked again
      this.upload(files);
    });
    this.#listenForDrops();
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

  /**
   * Open the window for a card; with `file` (an id) on that file: its group is opened and the file is read (a link to it, card #578). A file that is
   * not there leaves the window as it opens without one; the caller checks first and says that the file is gone.
   * @param {{id: string, number?: number}} task @param {{file?: string|null}} [options]
   */
  async open(task, { file = null } = {}) {
    this.task = task;
    this.data = null;
    this.selected = null;
    this.choices.clear();
    this.error.hidden = true;
    this.#showUploadError([]);
    this.#showFile(null);
    this.#render();
    if (!this.modal.isOpen) this.modal.open();
    await this.load();
    const found = file && this.task?.id === task.id ? findFile(this.data, file) : null;
    if (!found) return;
    this.choices.set(groupOf(this.data, file), true);
    this.#render();
    this.tree.querySelector(`[data-row="${CSS.escape(file)}"]`)?.scrollIntoView({ block: "nearest" });
    await this.#select(found);
  }

  /** The file that is open now (null: none). */
  #openFile() {
    return this.selected ? findFile(this.data, this.selected) : null;
  }

  /** A "Copy link" button (the copy button of long texts with the chain icon): it copies the Markdown link to the file `fileOf()` gives, with the
   * address of this instance, for a card's text or a comment. `label` is its tooltip and accessible name. */
  #linkButton(fileOf, label) {
    const button = new CopyButton({
      getText: () => {
        const file = fileOf();
        return file && this.task ? workbenchMarkdownLink(file, this.task.number ?? this.task.id, window.location.origin) : "";
      },
      label,
      always: true,
      icon: "link",
    });
    button.element.className = "icon-button icon-button--sm workbench__copy-link";
    button.element.hidden = false; // the row's list decides what is drawn; a file is always there when it is clicked
    return button;
  }

  async load() {
    const task = this.task;
    if (!task) return;
    const token = ++this.token;
    try {
      const data = await request(workbenchUrl(task.id));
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
    const uploads = this.data?.uploads ?? [];
    const persisted = this.data?.persisted ?? [];
    const none = isEmpty(this.data);
    this.empty.hidden = this.data === null || !none;
    this.summary.hidden = none;
    const totals = totalsOf(this.data);
    const counts = [executions.length ? plural("count.execution", totals.executions) : null, plural("workbench.summary", totals.files, { size: sizeText(totals.bytes) })];
    this.summary.textContent = none ? "" : counts.filter(Boolean).join(" · ");
    this.pick.hidden = none || this.selected !== null;
    this.tree.replaceChildren(...(none ? [] : [this.#table(executions, uploads, persisted)]));
  }

  /** ONE table with one header row; the uploads and the persisted files (if any) are the first groups, then each execution is a group row (a toggle) followed by the rows of its files, which are hidden while it is folded. */
  #table(executions, uploads, persisted) {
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
    table.append(
      thead,
      ...(uploads.length ? [this.#uploadGroup(uploads)] : []),
      ...(persisted.length ? [this.#persistedGroup(persisted)] : []),
      ...executions.map((execution, index) => this.#group(execution, index)),
    );
    const scroll = make("div", "ag-scroll");
    scroll.append(table);
    return scroll;
  }

  /** One execution as its own tbody: the group row (chevron, state, number, date, files and size), then its folders and files. */
  #group(execution, index) {
    const chip = make("span", "history-chip");
    const chipIcon = make("span");
    chipIcon.dataset.chipIcon = "";
    const chipText = make("span");
    chipText.dataset.chipText = "";
    chip.append(chipIcon, chipText);
    setChip(chip, execution.status);
    const { files, bytes } = summaryOf(execution);
    const head = [
      chip,
      make("span", "workbench__group-title", t("workbench.execution", { number: execution.number })),
      make("span", "workbench__group-when", formatDateTime(execution.started_at)),
      make("span", "workbench__group-count", plural("workbench.summary", files, { size: sizeText(bytes) })),
    ];
    const group = { kind: "execution", status: execution.status };
    const tools = canPersist(execution) && files ? [this.#persistAllButton(execution)] : [];
    return this.#groupBody({ key: execution.execution_id, open: isExpanded(this.choices, execution, index), label: String(execution.number), head, files: execution.files, group, tools });
  }

  /** The button of an execution's group row that persists every file it wrote (card #631); beside the toggle, never inside it. */
  #persistAllButton(execution) {
    const button = make("button", "icon-button icon-button--sm workbench__persist-all");
    button.type = "button";
    button.dataset.persistAll = execution.execution_id;
    const label = t("workbench.persist_all", { number: execution.number });
    button.setAttribute("aria-label", label);
    button.title = label;
    button.append(icon("bookmark"));
    button.addEventListener("click", () => this.#persist(persistExecutionUrl(this.task.id, execution.execution_id), t("workbench.execution", { number: execution.number })));
    return button;
  }

  /** The files the user uploaded as the group "Manual upload" (card #368): no state, no date, and a removal on each file. */
  #uploadGroup(uploads) {
    const { files, bytes } = summaryOf({ files: uploads });
    const head = [make("span", "workbench__group-title", t("workbench.manual_upload")), make("span", "workbench__group-count", plural("workbench.summary", files, { size: sizeText(bytes) }))];
    return this.#groupBody({ key: UPLOAD_GROUP, open: uploadsExpanded(this.choices), label: UPLOAD_GROUP, head, files: uploads, group: { kind: "upload" } });
  }

  /** The files of runs the user persisted as the group "Persisted" (card #631): each with the line of where it came from, and a removal. */
  #persistedGroup(persisted) {
    const { files, bytes } = summaryOf({ files: persisted });
    const head = [make("span", "workbench__group-title", t("workbench.persisted")), make("span", "workbench__group-count", plural("workbench.summary", files, { size: sizeText(bytes) }))];
    return this.#groupBody({ key: PERSISTED_GROUP, open: persistedExpanded(this.choices), label: PERSISTED_GROUP, head, files: persisted, group: { kind: "persisted" } });
  }

  /** A group as its own tbody: the group row (a toggle with a chevron and `head`, and `tools` beside it), then its folders and files, hidden while it is folded. */
  #groupBody({ key, open, label, head, files, group, tools = [] }) {
    const body = make("tbody", "workbench__group");
    body.dataset.execution = label;
    const row = make("tr", "workbench__group-row");
    const cell = make("td");
    cell.colSpan = 6;
    const line = make("div", "workbench__group-head");
    const toggle = make("button", "workbench__toggle");
    toggle.type = "button";
    toggle.setAttribute("aria-expanded", String(open));
    const chevron = make("span", "workbench__chevron");
    chevron.append(icon("chevron-right"));
    toggle.append(chevron, ...head);
    line.append(toggle, ...tools);
    cell.append(line);
    row.append(cell);
    const rows = rowsOf(files).map((entry) => (entry.kind === "folder" ? this.#folderRow(entry) : this.#fileRow(entry, group)));
    for (const tr of rows) tr.hidden = !open;
    // a button: Enter and Space toggle it without code of ours
    toggle.addEventListener("click", () => {
      const next = toggle.getAttribute("aria-expanded") !== "true";
      this.choices.set(key, next);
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

  #fileRow({ name, depth, file }, group) {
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
    if (group?.kind === "persisted") nameCell.append(this.#originLine(file));
    const size = make("td", "workbench__cell-num", sizeText(file.size));
    const type = make("td", "workbench__cell-muted", file.format);
    const written = make("td", "workbench__cell-muted", formatDateTime(file.written));
    const modified = make("td", "workbench__cell-muted", formatDateTime(file.modified));
    const end = make("td", "workbench__cell-end");
    end.append(this.#fileTools(file, group, end), icon("chevron-right"));
    tr.append(nameCell, size, type, written, modified, end);
    // the whole row opens the file, not only the name; the download link keeps its own click
    tr.addEventListener("click", (event) => {
      if (event.target.closest("a") || event.target.closest("button")) return;
      this.#select(file);
    });
    open.addEventListener("click", () => this.#select(file));
    return tr;
  }

  /** The line under a persisted file's name: the execution that wrote it, the node and when it was persisted. */
  #originLine(file) {
    const origin = originOf(file);
    const values = { number: origin.number, node: origin.node, when: formatDateTime(origin.when) };
    return make("span", "workbench__origin", origin.key === "workbench.origin" ? t("workbench.origin", values) : t("workbench.origin_when", values));
  }

  /** The actions of a file's row as one flexible icon list: copy link and download always, persist for a file of an execution that has ended, remove for the user's files.
   * The words "Copied" of the link button are announced from beside the list (they are not an entry of it). */
  #fileTools(file, group, end) {
    const tools = make("span", "workbench__tools");
    const list = new IconList(tools, FILE_TOOLS);
    const shown = new Set(fileActions(group));
    const linkLabel = `${t("workbench.copy_link")}: ${file.path}`;
    const link = this.#linkButton(() => file, linkLabel);
    end.append(link.status);
    list.add({ key: "link", element: link.element, visible: shown.has("link"), label: linkLabel });
    const download = make("a", "icon-button icon-button--sm workbench__download");
    download.href = downloadUrl(this.task.id, file.id);
    download.setAttribute("download", file.path.split("/").at(-1));
    download.append(icon("arrow-down"));
    list.add({ key: "download", element: download, visible: shown.has("download"), label: `${t("workbench.download")}: ${file.path}` });
    download.title = t("workbench.download");
    if (shown.has("persist")) {
      const persist = make("button", "icon-button icon-button--sm workbench__persist");
      persist.type = "button";
      persist.dataset.persist = file.id;
      persist.append(icon("bookmark"));
      persist.addEventListener("click", () => this.#persist(persistUrl(this.task.id, file.id), file.path));
      list.add({ key: "persist", element: persist, visible: true, label: `${t("workbench.persist")}: ${file.path}` });
      persist.title = t("workbench.persist");
    }
    if (shown.has("remove")) {
      const remove = make("button", "icon-button icon-button--sm workbench__remove");
      remove.type = "button";
      remove.dataset.remove = file.id;
      remove.append(icon("trash"));
      remove.addEventListener("click", () => this.#confirmRemove(file, group));
      list.add({ key: "remove", element: remove, visible: true, label: `${t("workbench.remove")}: ${file.path}` });
      remove.title = t("workbench.remove");
    }
    return tools;
  }

  // ── persisting a file of a run (card #631) ───────────────────────

  /** Persist a file or every file of an execution (`url`), then read the window again; a refusal (a limit, a run that has not ended) is shown under the toolbar with its reason. */
  async #persist(url, subject) {
    const task = this.task;
    if (!task || this.persisting) return;
    this.persisting = true;
    this.#showUploadError([]);
    try {
      await request(url, { method: "POST" });
    } catch (problem) {
      this.#showUploadError([t("workbench.persist_failed", { name: subject, reason: problem.detail ?? problem.message })]);
    } finally {
      this.persisting = false;
    }
    if (this.task?.id === task.id) await this.load();
  }

  // ── upload and removal (card #368) ───────────────────────────────

  /** Files dropped on the window are uploaded; while a drag with files is over it the window shows where they will land. */
  #listenForDrops() {
    const carriesFiles = (event) => [...(event.dataTransfer?.types ?? [])].includes("Files");
    const over = (on) => this.dropZone.classList.toggle("is-dropping", on);
    this.dropZone.addEventListener("dragenter", (event) => {
      if (!carriesFiles(event)) return;
      event.preventDefault();
      over(true);
    });
    this.dropZone.addEventListener("dragover", (event) => {
      if (!carriesFiles(event)) return;
      event.preventDefault(); // without it the browser would open the file instead of handing it to us
      event.dataTransfer.dropEffect = "copy";
      over(true);
    });
    this.dropZone.addEventListener("dragleave", (event) => {
      if (!this.dropZone.contains(event.relatedTarget)) over(false);
    });
    this.dropZone.addEventListener("drop", (event) => {
      if (!carriesFiles(event)) return;
      event.preventDefault();
      over(false);
      this.upload([...event.dataTransfer.files]);
    });
  }

  /**
   * Upload files one after the other to the card; a name that is taken asks for another one (the dialog to rename) before the next file goes. What
   * could not be uploaded is listed under the toolbar, with its reason; the list of files is read again at the end.
   * @param {File[]} files
   */
  async upload(files) {
    const task = this.task;
    if (!task || this.uploading || files.length === 0) return;
    this.uploading = true;
    this.uploadButton.disabled = true;
    this.uploadButton.setAttribute("aria-busy", "true");
    this.#showUploadError([]);
    const failures = [];
    try {
      for (const file of files) {
        const failure = await this.#uploadOne(task, file);
        if (failure) failures.push(failure);
      }
    } finally {
      this.uploading = false;
      this.uploadButton.disabled = false;
      this.uploadButton.removeAttribute("aria-busy");
    }
    this.#showUploadError(failures);
    if (this.task?.id === task.id) await this.load();
  }

  /** One file: read, send, and on a taken name ask for another one. Returns the line to show when it was not uploaded, else null. */
  async #uploadOne(task, file) {
    if (file.size > UPLOAD_CLIENT_MAX) return t("workbench.upload_too_large", { name: file.name, size: sizeText(file.size) });
    let bytes;
    try {
      bytes = new Uint8Array(await file.arrayBuffer());
    } catch {
      return t("workbench.upload_unreadable", { name: file.name });
    }
    const send = (name) => request(uploadUrl(task.id), { method: "POST", body: uploadBody(name, bytes) });
    try {
      await send(file.name);
      return null;
    } catch (problem) {
      if (!isNameTaken(problem) || !this.renameDialog) return t("workbench.upload_failed", { name: file.name, reason: problem.detail ?? problem.message });
      return this.#askForAnotherName(file.name, problem, send);
    }
  }

  /** The dialog to rename: it starts with the free name the server offered and uploads under the name typed; closing it without that is a skipped file. */
  #askForAnotherName(name, problem, send) {
    const dialog = this.renameDialog;
    return new Promise((resolve) => {
      let failure = t("workbench.upload_failed", { name, reason: problem.detail ?? problem.message });
      dialog.root.addEventListener("close", () => resolve(failure), { once: true });
      dialog.open({
        title: t("workbench.rename_title"),
        values: { name: nameToOffer(problem, name) },
        submitLabel: t("workbench.upload"),
        onSubmit: async ({ name: chosen }) => {
          await send(chosen);
          failure = null;
        },
      });
      dialog.setError(problem.detail ?? "");
    });
  }

  #showUploadError(lines) {
    this.uploadError.textContent = lines.join("\n");
    this.uploadError.hidden = lines.length === 0;
  }

  /** Ask before an uploaded or persisted file is removed; nothing else in the window can be removed. */
  #confirmRemove(file, group) {
    const task = this.task;
    if (!task || !this.confirmDialog) return;
    this.confirmDialog.open({
      title: group?.kind === "persisted" ? t("workbench.remove_persisted_title") : null,
      message: t("workbench.remove_message"),
      subject: file.path,
      confirmLabel: t("workbench.remove"),
      onConfirm: () => request(removeUrl(task.id, file.id), { method: "DELETE" }),
      onClose: () => {
        if (this.task?.id === task.id) this.load();
      },
    });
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
