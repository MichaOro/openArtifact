/* One execution of the history: the summary and its steps in order. Everything is text (textContent,
 * never innerHTML): output, reasons and data come from what ran. renderFacts() and renderStep() are
 * the parts to override or to add to; show() / update() are what the tab calls. The flow of the
 * execution is a page of its own (static/js/execution/); this view links to it ("Open flow"). */
import { durationText, executionSeconds, formatDuration, formatTime, isOpen, noteText, originLabel, setChip } from "./history-format.js";
import { contextBlock } from "./context-block.js";
import { getStep } from "./history-api.js";
import { RunningClock } from "./history-row.js";
import { fillStep } from "./history-step.js";
import { describeGroup, groupByItem } from "./item-groups.js";
import { t } from "../i18n.js";

export class HistoryDetail {
  /**
   * @param {object} options
   * @param {HTMLElement} options.root the detail section
   * @param {() => void} options.onBack
   * @param {(execution: object) => void} options.onDelete
   * @param {(execution: object) => void} [options.onRerun] the Rerun button (ADR-099); without it the detail has none
   */
  constructor({ root, onBack, onDelete, onRerun = null }) {
    this.root = root;
    this.heading = root.querySelector("[data-detail-heading]");
    this.facts = root.querySelector("[data-detail-facts]");
    this.note = root.querySelector("[data-detail-note]");
    this.steps = root.querySelector("[data-detail-steps]");
    this.empty = root.querySelector("[data-detail-empty]");
    this.contextHost = root.querySelector("[data-detail-context]");
    this.stepTemplate = document.getElementById("history-step-template");
    this.deleteButton = root.querySelector("[data-detail-delete]");
    this.rerunButton = root.querySelector("[data-detail-rerun]");
    this.rerunOffered = onRerun !== null; // the tab turns it off for an archived (read-only) artifact
    this.flowLink = root.querySelector("[data-detail-flow]");
    this.taskNumber = null; // set by the tab: the flow page's URL names the artifact by its number
    this.execution = null;
    this.loaded = false;
    this.groupState = new Map(); // which groups of items the user opened or folded (key -> open), kept while the steps are drawn again
    // the whole run time counts up while the execution runs (from its start time, once a second)
    this.clock = new RunningClock(() => this.#tickDuration());
    root.querySelector("[data-detail-back]").addEventListener("click", () => onBack());
    this.deleteButton.addEventListener("click", () => {
      if (this.deleteButton.getAttribute("aria-disabled") !== "true") onDelete(this.execution);
    });
    this.rerunButton?.addEventListener("click", () => {
      if (this.rerunButton.getAttribute("aria-disabled") !== "true") onRerun?.(this.execution);
    });
  }

  get executionId() {
    return this.execution?.id ?? null;
  }

  /** Start showing an execution from its summary; the steps follow with update(). */
  show(summary) {
    this.execution = summary;
    this.loaded = false;
    this.steps.replaceChildren();
    this.contextHost.replaceChildren();
    this.empty.hidden = true;
    this.renderSummary(summary);
  }

  /** The summary changed (an execution.updated event); the steps are fetched again by the caller. */
  patchSummary(summary) {
    this.execution = { ...this.execution, ...summary };
    this.renderSummary(this.execution);
  }

  /** The execution with its steps. */
  update(detail) {
    this.execution = detail;
    this.loaded = true;
    this.renderSummary(detail);
    const open = new Set([...this.steps.querySelectorAll("details[open]")].map((block) => block.dataset.key));
    const groups = groupByItem(detail.steps ?? []);
    const newest = groups.filter((g) => g.kind !== null).at(-1);
    this.steps.replaceChildren(...groups.flatMap((group) => (group.kind === null ? group.steps.map((step) => this.renderStep(step, open)) : [this.#renderGroup(group, open, group === newest)])));
    this.empty.hidden = !this.loaded || this.steps.children.length > 0;
    this.renderContext(detail.context);
  }

  /** The run context of the execution, read-only and collapsed (kept open if the user had opened it). */
  renderContext(context) {
    const wasOpen = this.contextHost.querySelector("details")?.open ?? false;
    const block = contextBlock({ key: "context", open: wasOpen });
    block.show(context);
    this.contextHost.replaceChildren(block);
  }

  focusHeading() {
    this.heading.focus();
  }

  renderSummary(execution) {
    this.heading.textContent = t("tasks.history_detail.execution_number", { number: execution.number });
    const running = isOpen(execution);
    this.deleteButton.setAttribute("aria-disabled", String(running));
    this.deleteButton.title = running ? t("tasks.history_detail.stop_first") : "";
    if (this.rerunButton) {
      this.rerunButton.hidden = !this.rerunOffered;
      this.rerunButton.setAttribute("aria-disabled", String(running));
      this.rerunButton.title = running ? t("tasks.history_detail.stop_first") : t("tasks.rerun.button");
    }
    this.flowLink.href = this.flowHref(execution);
    this.note.textContent = noteText(execution.note);
    this.note.hidden = !execution.note;
    this.renderFacts(execution);
  }

  /** Where the read-only flow of the execution is shown (a page of its own; the same URL the global menu will use). */
  flowHref(execution) {
    const base = `/artifacts/${encodeURIComponent(this.taskNumber ?? execution.task_id)}/executions/${encodeURIComponent(execution.id)}`;
    return this.taskNumber ? `${base}?from=card:${encodeURIComponent(this.taskNumber)}` : base; // the card's history leads back to the card
  }

  /** The summary list: a term and its value (text or a node) per line. */
  renderFacts(execution) {
    const chip = this.stepTemplate.content.querySelector("[data-step-outcome]").cloneNode(true);
    chip.removeAttribute("data-step-outcome");
    setChip(chip, execution.status);
    const startedAt = [execution.started_stage_name, execution.started_action_name].filter(Boolean).join(" › ");
    const rows = [
      [t("common.status"), chip],
      [t("executions.started"), this.#time(execution.started_at)],
      [t("executions.duration"), durationText(execution)],
      [t("common.pipeline"), execution.pipeline_name ?? ""],
      [t("execution.flow_page.started_at"), startedAt],
      [t("executions.started_by"), originLabel(execution.started_by)],
      [t("common.steps"), String(execution.step_count ?? this.steps.children.length)],
    ];
    this.facts.replaceChildren(
      ...rows.filter(([, value]) => value !== "").flatMap(([term, value]) => {
        const dt = document.createElement("dt");
        dt.textContent = term;
        const dd = document.createElement("dd");
        dd.append(value);
        if (term === t("executions.duration")) dd.dataset.liveDuration = "";
        return [dt, dd];
      }),
    );
    this.clock.update(execution.status === "running");
  }

  /** The run time of a running execution, counted from its start time. */
  #tickDuration() {
    const cell = this.facts.querySelector("[data-live-duration]");
    if (cell && this.execution?.status === "running") cell.textContent = formatDuration(executionSeconds(this.execution));
  }

  #time(iso) {
    const time = document.createElement("time");
    time.textContent = formatTime(iso);
    time.title = iso;
    time.dateTime = iso;
    return time;
  }

  /**
   * The steps that ran for one item of a For Each (card #238) or one round of a Repeat (card #239) as a folded group: "Item 3 of 8: src/main.py" or "Round 2 of 5", marked "failed" when a step of it failed. A group
   * that failed and the newest one are open, the others folded; what the user opened or folded stays so when the steps are drawn again.
   */
  #renderGroup(group, open, newest) {
    const { index, count, preview, failed } = describeGroup(group);
    const { kind } = group;
    const key = `group:${group.steps[0].id}`;
    const item = document.createElement("li");
    item.className = "history-group";
    item.dataset.groupKind = kind;
    if (kind === "item") item.dataset.itemIndex = String(index);
    else item.dataset.round = String(index);
    const block = document.createElement("details");
    block.dataset.key = key;
    block.open = this.groupState.get(key) ?? (failed || newest);
    const summary = document.createElement("summary");
    summary.addEventListener("click", () => this.groupState.set(key, !block.open)); // the user's choice only: opening it here for a failed item is not one
    summary.className = "history-group__summary";
    const title = kind === "round" ? (count ? t("tasks.history_detail.round_of", { index, count }) : t("tasks.history_detail.round", { index })) : count ? t("tasks.history_detail.item_of", { index, count }) : t("tasks.history_detail.item", { index });
    summary.append(Object.assign(document.createElement("span"), { className: "history-group__title", textContent: preview ? `${title}: ${preview}` : title }));
    if (failed) summary.append(Object.assign(document.createElement("span"), { className: "history-flag", textContent: t("tasks.history_detail.item_failed") }));
    const list = document.createElement("ol");
    list.className = "history-steps history-group__steps";
    list.append(...group.steps.map((step) => this.renderStep(step, open)));
    block.append(summary, list);
    item.append(block);
    return item;
  }

  /** One step as a list item. `open` holds the keys of the blocks the user had opened. */
  renderStep(step, open = new Set()) {
    const execution = this.execution;
    return fillStep(this.stepTemplate, step, open, { loadDetail: (one) => getStep(execution.task_id, execution.id, one.id) });
  }
}
