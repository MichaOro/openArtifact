/* Rerun finished executions (ADR-099) for the Executions page and the History tab of an artifact: ask first ONLY when the published version
 * is another one than an execution ran with (the same version needs no question), start them one after the other through the one
 * endpoint, and hand back what was started and what was refused and why. A refused item (the artifact runs already, is archived, the pipeline was never
 * published ...) never stops the others. Behaviour only; the texts are `tasks.rerun.*`. */
import { rerunExecution } from "./history-api.js";
import { rerunPlan, rerunQuestion, summarize } from "./rerun-model.js";
import { t } from "../i18n.js";

/**
 * @param {object[]} executions the ones to rerun (running ones are skipped)
 * @param {object} options
 * @param {import("../components/confirm-dialog.js").ConfirmDialog} options.confirm
 * @param {(execution: object) => string} options.labelOf how a refused one is named in the result
 * @param {(result: {started: number, refused: {id: string, label: string, reason: string}[]}) => void | Promise<void>} options.onResult
 * @param {(busy: boolean) => void} [options.onBusy]
 * @param {() => void} [options.onClose] the confirmation closed after the batch ran
 */
export async function rerunExecutions(executions, { confirm, labelOf, onResult, onBusy = () => {}, onClose }) {
  const plan = rerunPlan(executions);
  if (plan.ids.length === 0) return;
  const byId = new Map(executions.map((execution) => [execution.id, execution]));
  const run = async () => {
    onBusy(true);
    try {
      const results = [];
      for (const id of plan.ids) {
        try {
          await rerunExecution(id);
          results.push({ id, ok: true });
        } catch (error) {
          results.push({ id, ok: false, reason: error.message, label: labelOf(byId.get(id)) });
        }
      }
      await onResult(summarize(results));
    } finally {
      onBusy(false);
    }
  };
  const question = rerunQuestion(plan, (id) => labelOf(byId.get(id)));
  if (question === null) return run();
  confirm.open({
    title: t("tasks.rerun.title"),
    message: question.message,
    note: question.note,
    confirmLabel: t("tasks.rerun.confirm"),
    tone: "primary",
    onConfirm: run,
    onClose,
  });
}
