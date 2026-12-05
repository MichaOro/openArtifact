/* The built-in columns and row actions of the table of executions as the factories of the client slots
 * `openartifact.executions.columns` and `.row-actions` (ADR-131, addendum 21): one per part the server's region has, same keys
 * (slots.js). A column fills its cell of a row (`fill(cell, execution)`); a row action fills its button and says what a press does.
 * What was one function that filled the whole row is now one small function per part, called in the order of the slot. */
import { isOpen, noteText, plural, setChip } from "../tasks/history-format.js";
import { fillDeleteButton, fillDuration, fillOrigin, fillStopButton, fillTime } from "../tasks/history-row.js";
import { drawRunFlag } from "../components/run-flag.js";
import { t } from "../i18n.js";
import { assertBuiltins, BUILTIN_COLUMNS, BUILTIN_ROW_ACTIONS, COLUMNS_SLOT, ROW_ACTIONS_SLOT } from "./slots.js";

export const flowUrl = (e) => `/artifacts/${e.task.number}/executions/${encodeURIComponent(e.id)}?from=executions`;
export const artifactUrl = (e) => `/?artifact=${e.task.number}`;
export const pipelineUrl = (e) => `/pipelines/${encodeURIComponent(e.pipeline_id)}`;
const subjectOf = (e) => `execution #${e.number} of #${e.task.number}`;

/** @returns {Object<string, Function>} the factory of each built-in column, by key; each gives `{ fill(cell, execution) }` */
export function columnFactories() {
  const column = (fill) => () => ({ fill });
  return assertBuiltins(COLUMNS_SLOT, {
    select: column((cell, e) => {
      const box = cell.querySelector("[data-select]");
      box.disabled = isOpen(e);
      box.title = box.disabled ? t("executions.table.running_execution_cannot_be_deleted") : "";
      box.setAttribute("aria-label", t("executions.table.select_execution_number_number2", { number: e.number, number2: e.task.number }));
    }),
    status: column((cell, e) => setChip(cell.querySelector(".history-chip"), e.status)),
    artifact: column((cell, e) => {
      const artifact = cell.querySelector("[data-artifact]");
      artifact.textContent = `#${e.task.number} ${e.task.title}`;
      artifact.href = artifactUrl(e);
      artifact.title = t("executions.table.open_artifact_board");
    }),
    number: column((cell, e) => {
      const open = cell.querySelector("[data-open]");
      open.textContent = `#${e.number}`;
      open.href = flowUrl(e);
      open.setAttribute("aria-label", t("executions.table.open_flow_execution_number_number2", { number: e.number, number2: e.task.number }));
      drawRunFlag(cell.querySelector("[data-dry]"), e);
    }),
    pipeline: column((cell, e) => {
      const link = cell.querySelector("[data-pipeline-link]");
      const text = cell.querySelector("[data-pipeline-text]");
      link.hidden = !e.pipeline_exists;
      text.hidden = e.pipeline_exists;
      (e.pipeline_exists ? link : text).textContent = e.pipeline_name;
      if (e.pipeline_exists) {
        link.href = pipelineUrl(e);
        link.title = t("executions.table.open_pipeline_editor");
      }
      cell.querySelector("[data-pipeline-gone]").hidden = e.pipeline_exists;
    }),
    time: column((cell, e) => fillTime(cell.querySelector("[data-time]"), e.started_at)),
    duration: column((cell, e) => fillDuration(cell, e)),
    origin: column((cell, e) => fillOrigin(cell, e.started_by)),
    steps: column((cell, e) => {
      cell.textContent = String(e.step_count);
      cell.title = plural(e.step_count, "step");
    }),
    note: column((cell, e) => {
      const note = cell.querySelector("[data-note]");
      note.textContent = noteText(e.note);
      note.title = noteText(e.note);
    }),
    actions: column(() => {}), // the buttons are the parts of the slot `row-actions`
  }, BUILTIN_COLUMNS);
}

/**
 * @param {{onDelete: (execution: object) => void, onStop: (execution: object) => void}} deps what a press does (the page asks first)
 * @returns {Object<string, Function>} the factory of each built-in row action; each gives `{ selector, fill(button, execution), run(execution) }`
 */
export function rowActionFactories({ onDelete, onStop }) {
  return assertBuiltins(ROW_ACTIONS_SLOT, {
    // a running execution has the stop button where the trash is (ADR-076: a replacement, not two buttons)
    stop: () => ({ selector: "[data-stop]", fill: (button, e) => fillStopButton(button, e, subjectOf(e)), run: onStop }),
    delete: () => ({
      selector: "[data-delete]",
      fill: (button, e) => {
        fillDeleteButton(button, e, subjectOf(e));
        button.hidden = isOpen(e);
      },
      run: onDelete,
    }),
  }, BUILTIN_ROW_ACTIONS);
}
