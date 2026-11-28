/* The pure part of the START TARGET: the Pipeline, the Stage and the Action a run is handed over to, and how the three depend on each other
 * (one module for every place that picks them: the Pipeline / Stage / Action fields of the artifact dialog's rail and the rail of the window
 * that answers a question, ADR-103; components/start-target-rail.js draws it). No document access: tests/js/start-target-model.test.mjs.
 *
 * A target is `{pipeline, stage, action}`: ids, or a falsy value for "not chosen". `pipelines` are `{id, name}`, `chain` (the stages of the
 * chosen pipeline) `{id, name, first_action_id, actions: [{id, name}]}`. */

export const LEVELS = ["pipeline", "stage", "action"];

/** Nothing chosen: the start of a window that wants the person to decide every time. */
export const emptyTarget = () => ({ pipeline: "", stage: "", action: "" });

/** The choices of the three pickers for what is chosen so far: every pipeline; the stages of the chosen pipeline; the actions of the chosen
 * stage. A level whose parent is not chosen has no choices. */
export function choices({ pipelines = [], chain = [], pipeline = "", stage = "" } = {}) {
  const pick = (items) => items.map((item) => ({ value: item.id, label: item.name }));
  return {
    pipeline: pick(pipelines),
    stage: pipeline ? pick(chain) : [],
    action: stage ? pick(chain.find((s) => s.id === stage)?.actions ?? []) : [],
  };
}

/** The target after one level changed: a new pipeline clears the stage and the action, a new stage clears the action. */
export function afterChange(target, key) {
  const next = { ...target };
  if (key === "pipeline") Object.assign(next, { stage: "", action: "" });
  if (key === "stage") next.action = "";
  return next;
}

/** A target made consistent with what exists. A pipeline that is gone clears all three; a stage that is not in the chain and an action that is
 * not in the stage are cleared. With `autofill` (a card that is started where it stands) a missing stage becomes the first stage of the chain
 * and a missing action the first action of the stage; without it (a window that wants the person to choose) nothing is ever filled in. The
 * empty value is `""`, or `null` where the caller works with null (`empty`). */
export function settle(target, { pipelines = [], chain = [], autofill = false, empty = "" } = {}) {
  let { pipeline, stage, action } = target;
  if (pipeline && !pipelines.some((p) => p.id === pipeline)) return { pipeline: empty, stage: empty, action: empty };
  if (!pipeline) return { pipeline: empty, stage: empty, action: empty };
  let found = chain.find((s) => s.id === stage);
  if (!found && autofill) found = chain[0];
  if (!found) return { pipeline, stage: empty, action: empty };
  stage = found.id;
  const chosen = found.actions?.find((a) => a.id === action)?.id;
  action = chosen ?? (autofill ? (found.first_action_id ?? empty) : empty);
  return { pipeline, stage, action };
}

/** Whether all three are chosen (what a window that needs a target asks before it may send). */
export const isComplete = (target) => LEVELS.every((key) => Boolean(target?.[key]));

/** The levels that are still missing, in the order of the rail. */
export const missing = (target) => LEVELS.filter((key) => !target?.[key]);

/** What the three entries show: the name of each chosen level, or `dash` where nothing is chosen. */
export function names(target, { pipelines = [], chain = [], dash = "–" } = {}) {
  const stage = chain.find((s) => s.id === target?.stage);
  return {
    pipeline: pipelines.find((p) => p.id === target?.pipeline)?.name ?? dash,
    stage: stage?.name ?? dash,
    action: stage?.actions?.find((a) => a.id === target?.action)?.name ?? dash,
  };
}
