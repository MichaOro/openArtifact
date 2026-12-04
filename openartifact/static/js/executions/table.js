/* The rows of the global execution list, newest first, built from <template id="ex-row-template"> with
 * textContent only. Rows are appended in the order the server gives them (pages follow one another) and
 * updated in place afterwards; they never move, so nothing shifts under the cursor.
 *
 * The execution link of a row is its primary action (it opens the flow). A click anywhere else on the row
 * does the same for the mouse; the artifact and pipeline links and the row actions (stop, delete, and the ones other distributions add) keep their
 * own meaning. The columns and the row actions are the parts of the slots (ADR-131, addendum 21): each fills its cell or button, in the order
 * of the slot; a row is the template's cells, then every column fills its own, then every row action its button. */
import { isOpen } from "../tasks/history-format.js";
import { fillDuration, RunningClock } from "../tasks/history-row.js";
import { columnFactories, flowUrl, rowActionFactories } from "./columns.js";

export { artifactUrl, flowUrl, pipelineUrl } from "./columns.js";

/** The built-in parts, as the page gets them from the slots (parts.js): what each column fills and what each row action does. */
const builtinParts = (handlers) => ({
  columns: Object.entries(columnFactories()).map(([key, make]) => ({ key, ...make({}) })),
  actions: Object.entries(rowActionFactories(handlers)).map(([key, make]) => ({ key, ...make({}) })),
});

export class ExecutionTable {
  /**
   * @param {object} options
   * @param {HTMLElement} options.body the <tbody>
   * @param {(execution: object) => void} options.onDelete the delete button of a row was pressed
   * @param {(execution: object) => void} [options.onStop] the stop button of a running row was pressed
   * @param {(url: string) => void} options.onNavigate a click on the row itself (not on a link or button)
   * @param {(id: string, on: boolean) => void} [options.onSelect] a row's checkbox was changed
   * @param {{key: string, fill?: Function}[]} [options.columns] the columns in order (by default the built-in ones)
   * @param {{key: string, selector: string, fill?: Function, run?: Function}[]} [options.actions] the row actions in order (by default the built-in ones)
   */
  constructor({ body, onDelete, onStop = () => {}, onNavigate = (url) => window.location.assign(url), onSelect = () => {}, ...parts }) {
    const built = builtinParts({ onDelete, onStop });
    this.columns = parts.columns ?? built.columns;
    this.actions = parts.actions ?? built.actions;
    this.body = body;
    this.template = document.getElementById("ex-row-template");
    /** @type {Map<string, {execution: object, row: HTMLElement}>} */
    this.entries = new Map();
    this.clock = new RunningClock(() => {
      for (const { execution, row } of this.entries.values()) if (execution.status === "running") fillDuration(row.querySelector("[data-duration]"), execution);
    });
    body.addEventListener("change", (event) => {
      const box = event.target.closest("[data-select]");
      const row = box?.closest(".ex-row");
      if (row) onSelect(row.dataset.executionId, box.checked);
    });
    body.addEventListener("click", (event) => {
      if (event.target.closest(".ex-row__select")) return; // a checkbox is no way to open the row
      const row = event.target.closest(".ex-row");
      const entry = row && this.entries.get(row.dataset.executionId);
      if (!entry) return;
      const pressed = this.actions.find((action) => event.target.closest(action.selector));
      if (pressed) {
        const button = event.target.closest(pressed.selector);
        if (button.getAttribute("aria-disabled") !== "true") pressed.run?.(entry.execution);
      } else if (!event.target.closest("a") && !window.getSelection()?.toString()) onNavigate(flowUrl(entry.execution));
    });
  }

  get size() {
    return this.entries.size;
  }

  /** The oldest start among the rows (ms since the epoch); null when empty. */
  get oldestStart() {
    const times = [...this.entries.values()].map(({ execution }) => Date.parse(execution.started_at));
    return times.length ? Math.min(...times) : null;
  }

  get(id) {
    return this.entries.get(id)?.execution;
  }

  /** The ids of the rows shown that can be selected (a running execution cannot be deleted). */
  get selectableIds() {
    return [...this.entries.values()].filter(({ execution }) => !isOpen(execution)).map(({ execution }) => execution.id);
  }

  /** Show which rows are selected (checkboxes and row look). */
  markSelected(selection) {
    for (const [id, { row }] of this.entries) {
      const on = selection.has(id);
      row.classList.toggle("is-selected", on);
      row.querySelector("[data-select]").checked = on;
    }
  }

  /** Replace everything shown. */
  replace(executions) {
    for (const { row } of this.entries.values()) row.remove();
    this.entries.clear();
    this.append(executions);
  }

  /** Add rows at the end (the next page); a row that is already there is updated instead. */
  append(executions) {
    const fresh = [];
    for (const execution of executions) {
      const row = this.upsert(execution);
      if (row) fresh.push(row);
    }
    return fresh;
  }

  /** Update the row of a known execution in place with new summary fields; returns false if it is not shown. */
  patch(summary) {
    const entry = this.entries.get(summary.id);
    if (!entry) return false;
    this.upsert({ ...entry.execution, ...summary, task: entry.execution.task, pipeline_exists: entry.execution.pipeline_exists });
    return true;
  }

  /** Add the row at the end if new, else update it; returns the new row (undefined for an update). */
  upsert(execution) {
    let entry = this.entries.get(execution.id);
    const isNew = !entry;
    if (!entry) {
      entry = { execution, row: this.template.content.firstElementChild.cloneNode(true) };
      this.entries.set(execution.id, entry);
      this.body.append(entry.row);
    }
    entry.execution = execution;
    this.#fill(entry);
    this.clock.update(this.#anyRunning());
    return isNew ? entry.row : undefined;
  }

  remove(id) {
    const entry = this.entries.get(id);
    if (!entry) return;
    entry.row.remove();
    this.entries.delete(id);
    this.clock.update(this.#anyRunning());
  }

  /** The id of the row after (else before) this one, so focus can move on when it is deleted. */
  neighbour(id) {
    const row = this.entries.get(id)?.row;
    const near = row?.nextElementSibling ?? row?.previousElementSibling;
    return near?.dataset.executionId ?? null;
  }

  /** Focus a row's primary link (the table body when there is no such row). */
  focus(id) {
    (this.entries.get(id)?.row.querySelector("[data-open]") ?? this.body).focus();
  }

  dispose() {
    this.clock.dispose();
  }

  #anyRunning() {
    return [...this.entries.values()].some(({ execution }) => execution.status === "running");
  }

  #fill({ execution: e, row }) {
    row.dataset.executionId = e.id;
    row.dataset.status = e.status;
    for (const { key, fill } of this.columns) {
      const cell = row.querySelector(`[data-column="${key}"], .ex-row__${key}`);
      if (cell) fill?.(cell, e);
    }
    for (const { selector, fill } of this.actions) {
      const button = row.querySelector(selector);
      if (button) fill?.(button, e);
    }
  }
}
