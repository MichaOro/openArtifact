/* The pure parts of rerunning executions (ADR-099), shared by the Executions page and the History tab of an artifact: which of the
 * executions can be rerun, whether the question is asked (only when the published version is another one than the execution ran with),
 * whether the bulk button is on, and the result of a batch in words. No document access: tests/js/rerun-model.test.mjs. */
import { t } from "../i18n.js";

/** The states a rerun is offered for: an execution that is still running cannot be started again. */
const FINISHED = new Set(["done", "failed", "stopped"]);

/** Whether this one execution can be rerun from a row: it has finished (a running one is stopped first). */
export const canRerun = (execution) => FINISHED.has(execution.status);

/**
 * The change of version a rerun would bring for one execution, or ``null`` when there is nothing to say.
 *
 * A rerun runs the PUBLISHED version. It asks only when the execution ran with another one: ``from`` is the version it ran with (``0``: the
 * draft ran, a manual dry run uses the draft by default), ``to`` the published one now. Nothing is said when it is the same version, when
 * it is not known with which one the execution ran (``pipeline_version`` is ``null``: it was made before the version was recorded), and
 * when nothing is published (the rerun is refused with its own reason).
 *
 * @param {{pipeline_version?: number|null, pipeline_current_version?: number|null}} execution
 * @returns {{from: number, to: number}|null}
 */
export function versionChange(execution) {
  const from = execution.pipeline_version;
  const to = execution.pipeline_current_version;
  if (from === null || from === undefined || to === null || to === undefined) return null;
  return from === to ? null : { from, to };
}

/**
 * What a rerun of these executions would do: which ones are started and for which of them the published version is another one than they
 * ran with.
 *
 * @param {{id: string, status: string, pipeline_version?: number|null, pipeline_current_version?: number|null}[]} executions
 * @returns {{ids: string[], running: number, changes: {id: string, from: number, to: number}[]}}
 */
export function rerunPlan(executions) {
  const plan = { ids: [], running: 0, changes: [] };
  for (const execution of executions) {
    if (!canRerun(execution)) {
      plan.running += 1;
      continue;
    }
    plan.ids.push(execution.id);
    const change = versionChange(execution);
    if (change) plan.changes.push({ id: execution.id, ...change });
  }
  return plan;
}

/** The most examples named in the question of a batch. */
export const MOST_EXAMPLES = 3;

/**
 * The question before a rerun, or ``null`` when there is none (every execution ran with the published version, or it is not known).
 *
 * @param {ReturnType<typeof rerunPlan>} plan
 * @param {(id: string) => string} labelOf how an execution is named in an example ("#98 run 4")
 * @returns {{message: string, note: string}|null}
 */
export function rerunQuestion(plan, labelOf) {
  if (plan.changes.length === 0) return null;
  const message = t("tasks.rerun.message");
  if (plan.ids.length === 1) {
    const [change] = plan.changes;
    const note = change.from === 0 ? t("tasks.rerun.change_one_draft", { to: change.to }) : t("tasks.rerun.change_one", { from: change.from, to: change.to });
    return { message, note };
  }
  const examples = plan.changes
    .slice(0, MOST_EXAMPLES)
    .map((c) => (c.from === 0 ? t("tasks.rerun.example_draft", { label: labelOf(c.id), to: c.to }) : t("tasks.rerun.example", { label: labelOf(c.id), from: c.from, to: c.to })))
    .join("; ");
  return { message, note: t("tasks.rerun.change_many", { n: plan.changes.length, total: plan.ids.length, examples }) };
}

/**
 * The button of the bulk bar: on while the selection holds at least one finished execution, off with the reason (a key of the page's
 * texts) otherwise. "Select all N" is not rerun (the ones on pages not loaded are never started blind).
 *
 * @returns {{enabled: boolean, reason: "everything"|"running"|null}}
 */
export function rerunState(executions, everything) {
  if (everything) return { enabled: false, reason: "everything" };
  if (rerunPlan(executions).ids.length === 0) return { enabled: false, reason: "running" };
  return { enabled: true, reason: null };
}

/**
 * The result of a batch.
 *
 * @param {{id: string, ok: boolean, reason?: string, label?: string}[]} results one per execution that was started or refused
 * @returns {{started: number, refused: {id: string, label: string, reason: string}[]}}
 */
export function summarize(results) {
  const refused = results.filter((r) => !r.ok).map((r) => ({ id: r.id, label: r.label ?? r.id, reason: r.reason ?? "" }));
  return { started: results.length - refused.length, refused };
}

/** The most reasons named in the line of the result; the rest is "and N more". */
export const MOST_REASONS = 3;

/** The reasons of refused items for the line of the result: the first few, each "label: reason", then the number of the others. */
export function reasonLines(refused) {
  const shown = refused.slice(0, MOST_REASONS).map((r) => `${r.label}: ${r.reason}`);
  return { shown, more: Math.max(0, refused.length - shown.length) };
}

/** What a finished batch says: how many were started and, when some were refused, how many and why. `started` is the line for the
 * live region and the notice, `refused` (empty when none) the line for the alert. */
export function resultMessage(result) {
  const started = t("tasks.rerun.started", { n: result.started });
  if (result.refused.length === 0) return { started, refused: "" };
  const { shown, more } = reasonLines(result.refused);
  const head = t("tasks.rerun.refused", { n: result.refused.length });
  const tail = more ? ` ${t("tasks.rerun.and_more", { n: more })}` : "";
  return { started, refused: `${started}, ${head}: ${shown.join("; ")}${tail}` };
}
