/* The filter form: the search and pipeline fields, and behind the filter icon (PopoverPanel) the status and origin toggles, the kind, the
 * time range and "Reset". It reads and writes a Filters value; the page decides what a change means. Text fields are applied
 * after a short pause, the toggles at once. */
import { PopoverPanel } from "../components/popover-panel.js";
import { Filters } from "./filters.js";
import { t } from "../i18n.js";

const TYPING_MS = 300;

export class FilterBar {
  /**
   * @param {HTMLFormElement} form
   * @param {(filters: Filters) => void} onChange
   */
  constructor(form, onChange) {
    this.form = form;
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
      if (event.target.type === "checkbox" || event.target.type === "radio") this.#emit(this.#read());
    });
    for (const input of [this.pipeline, this.q]) {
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
    const count = filters.activeCount;
    this.activeBadge.textContent = count ? String(count) : "";
    this.activeBadge.hidden = !count;
    this.activeBadge.setAttribute("aria-label", count ? t("executions.filter_bar.active_count", { count }) : "");
    for (const button of this.resets) if (!button.closest("[data-empty-match]")) button.hidden = !filters.active;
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
