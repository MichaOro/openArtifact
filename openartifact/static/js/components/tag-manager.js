/* The management of a page's tags (ADR-176 addendum 1): a window with the tags of one management page, how many elements carry each, and
 * add, rename (click the name) and delete. Modelled on the labels of the cards (`tasks/labels-pane.js`, ADR-098) and drawn with their rows:
 * every change is sent at once and the answer, the whole pool, is drawn again; a tag that elements carry is deleted only after a question in
 * the row itself that names how many lose it (the server answers 409 `tag_in_use` with `used_by` first, then takes `confirm=true`). No colours,
 * no order of their own (the pool is by name). ONE window for the four pages: the page is given when it opens.
 *
 * The markup is `templates/components/tags_modal.html` (`tags_modal()`, id `tags-modal`), included once by a page that has tags.
 *
 *   openTagManager("pipelines");          // from a window's tag choice ("Manage tags…") or the page's menu
 *   const manager = new TagManager(new Modal(dialog));  manager.open("agents");
 *
 * The pool is the shared one of `page-tags.js`: a window's tag choice and the filter bar hear every change. */
import { InlineName } from "./inline-name.js";
import { Modal } from "./modal.js";
import { icon } from "./icons.js";
import { deleteKind, MAX_TAG_LENGTH, nameProblem } from "./page-tags-model.js";
import { tagPool } from "./page-tags.js";
import { t, tn } from "../i18n.js";

const make = (tag, className = "", text = "") => Object.assign(document.createElement(tag), { className, textContent: text });

/** The words for a name that cannot be taken (`nameProblem`). */
function problemText(problem) {
  return t(`components.tags.problem_${problem}`, { max: MAX_TAG_LENGTH });
}

export class TagManager {
  /** @param {Modal} modal the window of `tags_modal()` */
  constructor(modal) {
    this.modal = modal;
    this.root = modal.dialog;
    this.title = this.root.querySelector(".modal__title");
    this.body = this.root.querySelector("[data-tags-body]");
    this.page = null;
    this.pool = null;
    this.asking = null; // the id of the tag whose deletion waits for the answer
    this.off = null;
    this.error = make("p", "form-error");
    this.error.setAttribute("role", "alert");
    this.error.hidden = true;
    this.root.addEventListener("close", () => {
      this.off?.();
      this.off = null;
      this.asking = null;
    });
  }

  /** Open the window for one page's tags and load them. */
  async open(page) {
    this.page = page;
    this.asking = null;
    this.pool = tagPool(page);
    this.off?.();
    this.off = this.pool.subscribe((answer) => this.#draw(answer));
    this.title.textContent = t(`components.tags.title_${page}`);
    this.root.dataset.page = page;
    this.error.hidden = true;
    if (this.pool.current) this.#draw(this.pool.current);
    else this.body.replaceChildren(make("p", "field__help", t("components.tags.loading")));
    this.modal.open();
    try {
      await this.pool.load();
    } catch (error) {
      this.#fail(error);
    }
    this.body.querySelector("[data-tag-add]")?.focus();
  }

  #draw(answer) {
    if (this.asking && !answer.tags.some((tag) => tag.id === this.asking)) this.asking = null;
    const rows = make("ul", "lb-rows tm-rows");
    rows.setAttribute("aria-label", t(`components.tags.title_${this.page}`));
    for (const tag of answer.tags) rows.append(this.#row(tag));
    if (!answer.tags.length) rows.append(make("li", "field__help lb-empty", t("components.tags.none")));
    const keep = this.error.hidden ? "" : this.error.textContent;
    // an answer of the pool that comes while a name is typed (the load of the opened window) keeps the name and the focus of the field
    const before = this.body.querySelector("[data-tag-add]");
    const typed = before?.value ?? "";
    const focused = Boolean(before) && document.activeElement === before;
    this.body.replaceChildren(make("p", "field__help", t(`components.tags.intro_${this.page}`)), rows, this.#adder(answer), this.error);
    const input = this.body.querySelector("[data-tag-add]");
    if (input && typed && !input.disabled) input.value = typed;
    if (input && focused) input.focus();
    this.error.textContent = keep;
    this.error.hidden = !keep;
  }

  #row(tag) {
    const row = make("li", "lb-row tm-row");
    row.dataset.tagId = tag.id;
    const name = make("span", "lb-row__name", tag.name);
    new InlineName(name, {
      label: t("components.tags.name_label", { name: tag.name }),
      maxLength: MAX_TAG_LENGTH,
      keepOpenOnError: true,
      onCommit: (value) => this.#typed(() => {
        const problem = nameProblem(value, this.pool.current, { except: tag.id });
        if (problem) throw new Error(problemText(problem));
        return this.pool.rename(tag.id, value);
      }),
    });
    const count = make("span", "lb-row__count", tn(`components.tags.items_${this.page}`, tag.used_by));
    count.dataset.tagCount = "";
    const bin = make("button", "icon-button icon-button--sm is-danger");
    bin.type = "button";
    bin.title = t("components.tags.delete", { name: tag.name });
    bin.setAttribute("aria-label", bin.title);
    bin.dataset.tagDelete = "";
    bin.append(icon("trash"));
    bin.addEventListener("click", () => this.#delete(tag));
    row.append(name, count, bin);
    if (this.asking === tag.id) row.append(this.#question(tag));
    return row;
  }

  /** The question in the row: how many lose the tag, and the two answers. */
  #question(tag) {
    const wrap = make("div", "lb-confirm");
    wrap.dataset.tagConfirm = tag.id;
    const text = make("p", "ag-warning", t("components.tags.confirm_delete", { name: tag.name, items: tn(`components.tags.items_${this.page}`, tag.used_by) }));
    text.setAttribute("role", "alert");
    const yes = make("button", "button button--danger button--sm", t("components.tags.confirm_yes"));
    yes.type = "button";
    yes.dataset.tagConfirmYes = "";
    yes.addEventListener("click", () => this.#send(() => this.pool.remove(tag.id, { confirm: true })));
    const no = make("button", "button button--ghost button--sm", t("common.cancel"));
    no.type = "button";
    no.addEventListener("click", () => {
      this.asking = null;
      this.#draw(this.pool.current);
      this.body.querySelector(`[data-tag-id="${CSS.escape(tag.id)}"] [data-tag-delete]`)?.focus();
    });
    wrap.append(text, yes, no);
    queueMicrotask(() => yes.focus());
    return wrap;
  }

  /** The bin: a tag nobody carries goes at once; one that elements carry asks first. The count shown may be old (another tab gave the tag
   * since): the server's 409 says the true number, and the question takes it. */
  async #delete(tag) {
    if (deleteKind(tag) === "confirm") {
      this.asking = tag.id;
      this.#draw(this.pool.current);
      return;
    }
    try {
      await this.pool.remove(tag.id);
      this.error.hidden = true;
    } catch (error) {
      if (error.code === "tag_in_use") {
        const usedBy = Number(error.body?.used_by ?? 1);
        this.asking = tag.id;
        this.#draw({ ...this.pool.current, tags: this.pool.current.tags.map((x) => (x.id === tag.id ? { ...x, used_by: usedBy } : x)) });
        return;
      }
      this.#fail(error);
    }
  }

  #adder(answer) {
    const form = make("form", "lb-add");
    form.noValidate = true;
    const input = Object.assign(make("input", "field__control lb-add__name"), { type: "text", maxLength: MAX_TAG_LENGTH, placeholder: t("components.tags.add_placeholder") });
    input.setAttribute("aria-label", t("components.tags.add_label"));
    input.dataset.tagAdd = "";
    const button = Object.assign(make("button", "button button--ghost button--sm"), { type: "submit" });
    button.append(icon("plus"), make("span", "", t("common.add")));
    const full = answer.tags.length >= (answer.max_tags ?? Infinity);
    input.disabled = full;
    button.disabled = full;
    if (full) form.title = t("components.tags.full", { max: answer.max_tags });
    form.append(input, button);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      event.stopPropagation(); // never the form of a window under this one
      const problem = nameProblem(input.value, this.pool.current);
      if (problem === "empty") return;
      if (problem) {
        this.#fail(new Error(problemText(problem)));
        return;
      }
      if (await this.#send(() => this.pool.create(input.value))) {
        const field = this.body.querySelector("[data-tag-add]");
        if (field) {
          field.value = ""; // made: the field is free for the next one
          field.focus();
        }
      }
    });
    return form;
  }

  /** A rename typed in place: a refusal rejects, so the editor stays open with the words under the field. */
  async #typed(call) {
    if (!(await this.#send(call))) throw new Error(this.error.textContent);
    this.error.hidden = true;
  }

  /** Run one change; the pool's listeners draw the answer. A refusal is shown under the list (the server's words). */
  async #send(call) {
    try {
      await call();
      this.asking = null;
      this.error.hidden = true;
      this.#draw(this.pool.current);
      return true;
    } catch (error) {
      this.#fail(error);
      return false;
    }
  }

  #fail(error) {
    const detail = typeof error?.detail === "string" && error.detail ? error.detail : null;
    this.error.textContent = detail ?? error?.fieldErrors?.name ?? error?.message ?? t("components.tags.could_not_save");
    this.error.hidden = false;
  }
}

let shared = null;

/** Open the management of a page's tags in the page's window (`tags_modal()`); false when the page has no such window. */
export function openTagManager(page) {
  const dialog = document.getElementById("tags-modal");
  if (!dialog) return false;
  shared ??= new TagManager(new Modal(dialog));
  shared.open(page);
  return true;
}

/** Whether this page can open the management of tags (it included `tags_modal()`). */
export function canManageTags() {
  return Boolean(document.getElementById("tags-modal"));
}
