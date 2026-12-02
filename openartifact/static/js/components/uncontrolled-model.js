/* The list behind the overlay of the executions the SYSTEM ended without a stop by the owner (ADR-106). Pure: which executions the overlay
 * shows, how a row reads, what an event or an acknowledge changes, and when the overlay opens and closes by itself. The window is
 * components/uncontrolled-section.js (a section of components/system-overlay.js); tests/js/uncontrolled-model.test.mjs. */

/** The causes the server names (`end_cause`): the application was restarted while it ran, nothing pointed to it any more, an unexpected error. */
export const CAUSES = ["restart", "lost", "crash"];

/** An execution the overlay lists: ended by the system and not acknowledged yet. */
export const isUnseen = (execution) => Boolean(execution?.end_cause) && !execution.acknowledged;

/** The unseen ones, newest first (the server's order is kept; a list of the page is only ever filtered). */
export const unseenOf = (executions) => (executions ?? []).filter(isUnseen);

/** "#<artifact>/#<execution>" the way the executions page names a run. */
export const runName = (execution) => `#${execution.task?.number ?? "?"}/#${execution.number}`;

/** The kind of a run for its chip: "observed", "dry" or "real". */
export const kindOf = (execution) => (execution.observed ? "observed" : execution.dry_run ? "dry" : "real");

/**
 * What a row says, as plain values (the window turns them into text and elements).
 * @param {object} execution an execution of the list (with its `task`)
 */
export function rowOf(execution) {
  return {
    id: execution.id,
    name: runName(execution),
    title: execution.task?.title ?? "",
    number: execution.task?.number ?? null,
    pipeline: execution.pipeline_name ?? "",
    cause: CAUSES.includes(execution.end_cause) ? execution.end_cause : "restart",
    reason: execution.note ?? "",
    kind: kindOf(execution),
    startedAt: execution.started_at,
    endedAt: execution.finished_at ?? null,
  };
}

/** The list after an event told that these ids were acknowledged (somewhere else, in another tab or by API/MCP). */
export const without = (executions, ids) => {
  const gone = new Set(ids ?? []);
  return executions.filter((execution) => !gone.has(execution.id));
};

/** The ids the list gained compared with what was shown before (an event names ids; the window reads them again). */
export const added = (before, after) => {
  const known = new Set(before.map((execution) => execution.id));
  return after.filter((execution) => !known.has(execution.id));
};

/** Whether the overlay is open now: it opens as soon as there is something unseen and closes by itself when the list is empty. */
export const shouldBeOpen = (executions) => unseenOf(executions).length > 0;

/**
 * Where "Open" goes: the flow page of the execution, with the `from` convention of the app (the back button knows the origin).
 * @param {object} execution
 */
export const flowUrl = (execution) => `/artifacts/${execution.task?.number}/executions/${encodeURIComponent(execution.id)}?from=executions`;

/** The Executions page with the filter that shows the ones the system ended (they count as seen when the user goes there, so not only the unseen). */
export const overviewUrl = () => "/executions?ended=system";

/** Which page may show the overlay: not the sign-in page (the browser API answers 401 there anyway). */
export const mayShow = (pathname) => !pathname.startsWith("/login");

/** How long after the window appeared a click or a key on a row or on the footer buttons is ignored (ms): the window can pop up under the pointer
 * or while the owner is typing, and such a click or key was not meant for it (ADR-106 addendum 2). */
export const ARM_MS = 600;

/** Whether the window is ready for a deliberate action: it was shown at least `delay` ms ago (`shownAt`: a timestamp in ms, or null while closed). */
export const isArmed = (shownAt, now, delay = ARM_MS) => shownAt !== null && shownAt !== undefined && now - shownAt >= delay;
