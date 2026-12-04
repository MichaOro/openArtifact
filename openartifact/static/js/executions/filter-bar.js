/* The filter form: the search and pipeline fields, and behind the filter icon (PopoverPanel) the status and origin toggles, the kind, the
 * time range and "Reset". It reads and writes a Filters value; the page decides what a change means. Text fields are applied
 * after a short pause, the toggles at once. The fields other distributions add (ADR-131, addendum 21) are inputs named like their
 * query parameter (`extraParams`): checkboxes and radios give the checked values, a text field or a select its value; they travel in
 * `Filters.extra`. */
import { PopoverPanel } from "../components/popover-panel.js";
import { Filters } from "./filters.js";
import { t } from "../i18n.js";

const TYPING_MS = 300;

export class FilterBar {
  /**
   * @param {HTMLFormElement} form
   * @param {(filters: Filters) => void} onChange
   * @param {string[]} [extraParams] the names of the inputs other distributions added
   */
  constructor(form, onChange, extraParams = []) {
    this.form = form;
    this.extraParams = extraParams;
    this.onChange = onChange;
    this.filters = new Filters();
    this.timer = null;
    this.pipeline = form.elements.pipeline;
    this.q = form.elements.q;
    this.panel = new PopoverPanel({ trigger: form.querySelector("[data-filters-toggle]"), panel: form.querySelector("[data-filters-panel]") });
    this.activeBadge = form.querySelector("[data-filters-active]");
    this.custom = form.querySelector("[data-custom]");
    this.resets = [...document.querySelectorAll("[data-reset]")];

    form.addEventListener("submit", (event) => {
      event.preventDefault();
      this.#flush();
    });
    form.addEventListener("change", (event) => {
      if (event.target.type === "checkbox" || event.target.type === "radio" || this.#isExtra(event.target)) this.#emit(this.#read());
    });
    for (const input of [this.pipeline, this.q, ...this.#extraTexts()]) {
      input.addEventListener("input", () => {
        window.clearTimeout(this.timer);
        this.timer = window.setTimeout(() => this.#flush(), TYPING_MS);
      });
      input.addEventListener("keydown", (event) => {
        if (event.key === "Enter") this.#flush();
      });
    }
    form.querySelector("[data-custom-clear]").addEventListener("click", () => this.#emit(this.filters.with({ since: "", until: "" })));
    for (const button of this.resets) button.addEventListener("click", () => this.#emit(new Filters({ pageSize: this.filters.pageSize })));
  }

  /** Show these filters in the controls (they came from the URL or from a counter). */
  setFilters(filters) {
    window.clearTimeout(this.timer);
    this.filters = filters;
    for (const box of this.form.querySelectorAll("input[name=status]")) box.checked = filters.status.includes(box.value);
    for (const box of this.form.querySelectorAll("input[name=started_by]")) box.checked = filters.startedBy.includes(box.value);
    const ended = this.form.querySelector("input[name=ended]");
    if (ended) ended.checked = filters.ended;
    const unseen = this.form.querySelector("input[name=unseen]");
    if (unseen) unseen.checked = filters.unseen;
    for (const radio of this.form.querySelectorAll("input[name=dry_run]")) radio.checked = radio.value === "all" ? filters.dryRun === "" : radio.value === filters.dryRun;
    if (document.activeElement !== this.pipeline) this.pipeline.value = filters.pipeline;
    if (document.activeElement !== this.q) this.q.value = filters.q;
    for (const radio of this.form.querySelectorAll("input[name=range]")) radio.checked = !filters.custom && (radio.value === "all" ? filters.range === "" : radio.value === filters.range);
    this.custom.hidden = !filters.custom;
    if (filters.custom) {
      const since = filters.since ? new Date(filters.since).toLocaleString() : "";
      const until = filters.until ? new Date(filters.until).toLocaleString() : "";
      const range = since && until ? t("executions.filter_bar.range_between", { since, until }) : since ? t("executions.filter_bar.range_since", { since }) : until ? t("executions.filter_bar.range_until", { until }) : "";
      this.custom.querySelector("[data-custom-text]").textContent = t("executions.filter_bar.custom_range", { range });
    }
    for (const name of this.extraParams) {
      const values = filters.extra[name] ?? [];
      for (const input of this.#extraInputs(name)) {
        if (input.type === "checkbox" || input.type === "radio") input.checked = values.includes(input.value);
        else if (document.activeElement !== input) input.value = values[0] ?? "";
      }
    }
    const count = filters.activeCount;
    this.activeBadge.textContent = count ? String(count) : "";
    this.activeBadge.hidden = !count;
    this.activeBadge.setAttribute("aria-label", count ? t("executions.filter_bar.active_count", { count }) : "");
    for (const button of this.resets) if (!button.closest("[data-empty-match]")) button.hidden = !filters.active;
  }

  #extraInputs(name) {
    return [...this.form.elements].filter((input) => input.name === name);
  }

  #isExtra(input) {
    return this.extraParams.includes(input.name);
  }

  /** The text fields of the extra filters: applied after a pause, like the search fields (a select or a toggle at once). */
  #extraTexts() {
    return [...this.form.elements].filter((input) => this.#isExtra(input) && input.tagName === "INPUT" && !["checkbox", "radio"].includes(input.type));
  }

  #readExtra() {
    return Object.fromEntries(
      this.extraParams.map((name) => [
        name,
        this.#extraInputs(name).flatMap((input) => (input.type === "checkbox" || input.type === "radio" ? (input.checked ? [input.value] : []) : [input.value])),
      ]),
    );
  }

  #read() {
    const checked = (name) => [...this.form.querySelectorAll(`input[name=${name}]:checked`)].map((box) => box.value);
    const picked = this.form.querySelector("input[name=range]:checked")?.value; // "all" is no preset
    const range = picked === "all" ? "" : (picked ?? "");
    const dryRunPicked = this.form.querySelector("input[name=dry_run]:checked")?.value ?? "all";
    const keepsCustom = this.filters.custom && picked === undefined;
    const unseen = Boolean(this.form.querySelector("input[name=unseen]:checked"));
    return this.filters.with({
      ended: Boolean(this.form.querySelector("input[name=ended]:checked")) || unseen,
      unseen,
      status: checked("status"),
      startedBy: checked("started_by"),
      dryRun: dryRunPicked === "all" ? "" : dryRunPicked,
      pipeline: this.pipeline.value,
      q: this.q.value,
      range,
      since: keepsCustom ? this.filters.since : "",
      until: keepsCustom ? this.filters.until : "",
      extra: this.#readExtra(),
    });
  }

  #flush() {
    window.clearTimeout(this.timer);
    this.#emit(this.#read());
  }

  #emit(filters) {
    if (filters.toSearch() === this.filters.toSearch()) return;
    this.setFilters(filters);
    this.onChange(filters);
  }
}
