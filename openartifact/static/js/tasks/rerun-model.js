/* The pure parts of rerunning executions (ADR-099), shared by the Executions page and the History tab of an artifact: which of the
 * executions can be rerun, how many of them are real runs (those ask first: they write again), whether the bulk button is on, and the
 * result of a batch in words. No document access: tests/js/rerun-model.test.mjs. */
import { t } from "../i18n.js";

/** The states a rerun is offered for: an execution that is still running cannot be started again. */
const FINISHED = new Set(["done", "failed", "stopped"]);

/** Whether this one execution can be rerun from a row: it has finished (a running one is stopped first). */
export const canRerun = (execution) => FINISHED.has(execution.status);

/**
 * What a rerun of these executions would do.
 *
 * A manual dry run reruns as a dry run and writes nothing. Everything else counts as real: a real run, and an observed run, which
 * is a start that nobody asked to be a dry run (the observe mode of its pipeline decides again when it starts, and that may be
 * "not observed any more").
 *
 * @param {{id: string, status: string, dry_run?: boolean, observed?: boolean}[]} executions
 * @returns {{ids: string[], real: number, dry: number, running: number}}
 */
export function rerunPlan(executions) {
  const plan = { ids: [], real: 0, dry: 0, running: 0 };
  for (const execution of executions) {
    if (!canRerun(execution)) {
      plan.running += 1;
      continue;
    }
    plan.ids.push(execution.id);
    if (execution.dry_run && !execution.observed) plan.dry += 1;
    else plan.real += 1;
  }
  return plan;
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
