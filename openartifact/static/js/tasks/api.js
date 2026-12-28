/* Thin client for the /api/tasks endpoints, the runs of the tasks and the stages of a pipeline. */

import { request, requestList } from "../http.js";

export const listTasks = () => request("/api/tasks");

/** The board's list: a text of more than a few words comes as its first words (`preview`, `body` is null), the dialog reads the card for the whole text. */
export const listBoardTasks = () => request("/api/tasks?body=preview");

/** The personal settings (the board reads `board_view` from them). */
export const getPersonalSettings = () => request("/api/settings/personal");

/** One artifact with its body filled in (`body_resolved`); the list carries only the board's preview. */
export const getTask = (id) => request(`/api/tasks/${encodeURIComponent(id)}`);

/** @param {{title: string, body: string, status: string}} task */
export const createTask = (task) =>
  request("/api/tasks", { method: "POST", body: JSON.stringify(task) });

/**
 * Partial update of a task: any of title, body, status, parent_id (null = no parent) and fields (the values of
 * the artifact fields, merged; null clears one).
 * @param {string} id
 * @param {{title?: string, body?: string|null, status?: string, parent_id?: string|null}} fields
 */
export const updateTask = (id, fields) =>
  request(`/api/tasks/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify(fields) });

/**
 * Move a task to another lane and/or to a position inside a lane.
 * @param {string} id
 * @param {{status?: string, beforeId?: string|null}} placement
 *   beforeId: put it before this task; null = end of the lane; omitted = keep (same lane) or top
 *   (other lane).
 */
export const placeTask = (id, { status, beforeId } = {}) => {
  const fields = {};
  if (status !== undefined) fields.status = status;
  if (beforeId !== undefined) fields.before_id = beforeId;
  return updateTask(id, fields);
};

/** @param {string} id */
export const deleteTask = (id) =>
  request(`/api/tasks/${encodeURIComponent(id)}`, { method: "DELETE" });

const post = (url, body) => request(url, { method: "POST", body: body && JSON.stringify(body) });

export const listRuns = () => request("/api/runs?view=board");

/** @param {string} taskId @param {{pipeline_id: string, stage_id: string, action_id: string|null}} start where to start */
export const startRun = (taskId, start) => post(`/api/tasks/${encodeURIComponent(taskId)}/run`, start);

export const stopRun = (taskId) => post(`/api/tasks/${encodeURIComponent(taskId)}/run/stop`);

/** The stages of a pipeline with their actions (the pipelines themselves: listGraphs("pipeline")). */
export const listStages = (pipelineId) => request(`/api/pipelines/${encodeURIComponent(pipelineId)}/stages`);

/** The card fields a pipeline needs, each with what this card has for it (ADR-116, addendum 3): `[{name, required, used_by, defined, empty}]`. */
export const getNeededFields = (taskId, pipelineId) => request(`/api/tasks/${encodeURIComponent(taskId)}/needed-fields?pipeline_id=${encodeURIComponent(pipelineId)}`);

/** The same answer for a card that is not made yet (the create dialog): what a new card has is only what the fields default to. */
export const getNeededFieldsOfNew = (pipelineId) => request(`/api/pipelines/${encodeURIComponent(pipelineId)}/needed-fields`);

/** The archive (ADR-071, ADR-180): one page of the archived cards for the query of its list bar (`archive-model.js`, `archiveQuery`),
 * `{items, total}`. */
export const listArchive = (query) => requestList(`/api/tasks?${query}`);

/** The archived cards that have this card as their parent (direct children), the newest archived first (ADR-095 add.1). */
export const listArchivedChildren = (parentId) =>
  request(`/api/tasks?archived=only&sort=archived_at&order=desc&limit=500&parent=${encodeURIComponent(parentId)}`);

/** Move a card into the archive by hand / take it out again (back on top of the lane it came from). */
export const archiveTask = (id) => post(`/api/tasks/${encodeURIComponent(id)}/archive`);
export const unarchiveTask = (id) => post(`/api/tasks/${encodeURIComponent(id)}/unarchive`);
