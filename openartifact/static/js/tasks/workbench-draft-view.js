/* The files that go with a card that is being created (ADR-123 addendum, ADR-114): the rail's Workbench entry opens this small window while the card does not
 * exist yet. The user adds text files and takes them out again; the files stay in the browser's memory (workbench-draft-model.js) and are sent to the card after
 * it was created. A file that cannot be taken (not text, too large, a taken name, over a limit) is refused here with the reason, by the limits the server has.
 * Nothing is sent from this window. The read-only explorer of a saved card is another window (workbench-view.js). */
import { icon } from "../components/icons.js";
import { make } from "../components/management-page.js";
import { plural, t } from "../i18n.js";
import { addFile, limitsOf, removeFile, totalsOf } from "./workbench-draft-model.js";
import { sizeText } from "./workbench-model.js";

export class WorkbenchDraftView {
  /**
   * @param {object} options
   * @param {import("../components/modal.js").Modal} options.modal
   * @param {() => Promise<object|null>} options.loadLimits the run limits of the server (`workbench_max_*`); `null` or a failure: the server's defaults
   * @param {(files: {name: string, bytes: Uint8Array}[]) => void} options.onChange the list of files changed
   */
  constructor({ modal, loadLimits, onChange }) {
    this.modal = modal;
    this.loadLimits = loadLimits;
    this.onChange = onChange;
    this.files = [];
    this.limits = limitsOf(null);
    const root = modal.dialog;
    this.list = root.querySelector("[data-wbd-list]");
    this.empty = root.querySelector("[data-wbd-empty]");
    this.summary = root.querySelector("[data-wbd-summary]");
    this.error = root.querySelector("[data-wbd-error]");
    this.input = root.querySelector("[data-wbd-input]");
    root.querySelector("[data-wbd-add]").addEventListener("click", () => this.input.click());
    this.input.addEventListener("change", () => {
      const chosen = [...this.input.files];
      this.input.value = ""; // the same file can be chosen again
      this.add(chosen);
    });
  }

  /** Open the window for the files chosen so far (it shows them; changes go to `onChange`). @param {{name: string, bytes: Uint8Array}[]} files */
  async open(files) {
    this.files = files;
    this.#showProblems([]);
    this.#render();
    this.modal.open();
    try {
      this.limits = limitsOf(await this.loadLimits());
    } catch {
      this.limits = limitsOf(null); // the server's defaults: the server judges every file again when it is sent
    }
  }

  /** Add files one after the other; what cannot be taken is listed with its reason, the rest is kept. @param {File[]} chosen */
  async add(chosen) {
    const problems = [];
    for (const file of chosen) {
      // the size is looked at before the file is read, so a file that is far too large never fills the memory
      const early = addFile(this.files, { name: file.name, bytes: { length: file.size } }, this.limits);
      if (early.problem) {
        problems.push(early.problem);
        continue;
      }
      let bytes;
      try {
        bytes = new Uint8Array(await file.arrayBuffer());
      } catch {
        problems.push({ code: "unreadable", name: file.name });
        continue;
      }
      const next = addFile(this.files, { name: file.name, bytes }, this.limits);
      if (next.problem) problems.push(next.problem);
      else this.files = next.files;
    }
    this.#showProblems(problems);
    this.#render();
    this.onChange(this.files);
  }

  #remove(name) {
    this.files = removeFile(this.files, name);
    this.#showProblems([]);
    this.#render();
    this.onChange(this.files);
  }

  #render() {
    this.list.replaceChildren(...this.files.map((file) => this.#item(file)));
    this.empty.hidden = this.files.length > 0;
    const totals = totalsOf(this.files);
    this.summary.hidden = this.files.length === 0;
    this.summary.textContent = this.files.length ? plural("workbench.summary", totals.files, { size: sizeText(totals.bytes) }) : "";
  }

  #item(file) {
    const item = make("li", "workbench-draft__item");
    item.dataset.draftFile = file.name;
    const remove = make("button", "icon-button icon-button--sm");
    remove.type = "button";
    remove.setAttribute("aria-label", `${t("workbench.remove")}: ${file.name}`);
    remove.title = t("workbench.remove");
    remove.append(icon("trash"));
    remove.addEventListener("click", () => this.#remove(file.name));
    item.append(make("span", "workbench-draft__name", file.name), make("span", "workbench-draft__size", sizeText(file.bytes.length)), remove);
    item.querySelector(".workbench-draft__name").title = file.name;
    return item;
  }

  #showProblems(problems) {
    this.error.textContent = problems.map((problem) => t(`workbench.draft_problem_${problem.code}`, { name: problem.name, size: sizeText(problem.size ?? 0), max: problem.max !== undefined ? (problem.code === "too_many" ? String(problem.max) : sizeText(problem.max)) : "" })).join("\n");
    this.error.hidden = problems.length === 0;
  }
}
