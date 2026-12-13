/* The pure parts of the archive view (ADR-071, ADR-180): the filters and orders of its list bar, the query for the server, its part of
 * the page's address, and the rows of the Context tab. No document access: tests/js/archive-model.test.mjs.
 *
 * The archive is filtered, searched, ordered and paged on the server (`GET /api/tasks?archived=only`, card #586). The search and the
 * orders it had in the browser (`SORTS`, `searchText`, `archiveMatches`, `archiveRank` below) are what the server does now
 * (`openartifact/tasks/listing.py`); they wait in the quarantine. */
import { t } from "../i18n.js";

/** The names of the archive's list in the page's address start with this (the board's search has `q`): `?view=archive&archive.q=…`. */
export const ARCHIVE_PREFIX = "archive.";
/** The value of `view` in the board page's address while the archive is shown. */
export const ARCHIVE_VIEW = "archive";

/** The orders of the archive (the bar's values; the archive's newest first is the default) and what the server is asked for. */
export const ARCHIVE_SORTS = Object.freeze([
  { value: "archived", sort: "archived_at", order: "desc", label: () => t("archive.sort_newest") },
  { value: "archived_asc", sort: "archived_at", order: "asc", label: () => t("archive.sort_oldest") },
  { value: "title", sort: "title", order: "asc", label: () => t("archive.sort_title") },
  { value: "title_desc", sort: "title", order: "desc", label: () => t("archive.sort_title_desc") },
  { value: "created", sort: "created_at", order: "desc", label: () => t("archive.sort_created") },
  { value: "created_asc", sort: "created_at", order: "asc", label: () => t("archive.sort_created_asc") },
  { value: "number", sort: "number", order: "desc", label: () => t("archive.sort_number") },
  { value: "number_asc", sort: "number", order: "asc", label: () => t("archive.sort_number_asc") },
]);

/** The periods of "Archived": the last day, 7 and 30 days (seconds up to now when the list is loaded); "Custom" is a range of days. */
export const PERIODS = Object.freeze({ "1d": 86400, "7d": 7 * 86400, "30d": 30 * 86400 });

/** `from_lane` of a lane that no longer exists; `pipeline` of a card without one (the server's words, ADR-180). */
export const LANE_GONE = "deleted";
export const NO_PIPELINE = "none";

/**
 * The filters of the archive's bar (`list-filter-bar.js`), in the order of the panel: the lane a card was archived from and the period
 * first (each is two clicks away: the filter button, then the chip), then the status, the labels (every one, AND), the parent, the open
 * questions, and the pipeline with its stage last (side by side when the panel has two columns). Every key is the parameter of the API. The options of the lanes, states, labels and pipelines come from
 * the board (`setOptions`); a stage's from its pipeline (`loadStages`).
 * @param {(pipelineId: string) => Promise<{value: string, label: string}[]>} loadStages
 */
export function archiveFilters(loadStages) {
  return [
    { key: "from_lane", kind: "choice", dynamic: true, label: t("archive.filter_lane"), options: [] },
    {
      key: "period",
      kind: "period",
      label: t("archive.filter_period"),
      presets: PERIODS,
      since: "archived_since",
      until: "archived_until",
      options: Object.keys(PERIODS).map((value) => ({ value, label: t(`archive.period_${value}`) })),
    },
    { key: "state", kind: "choice", dynamic: true, label: t("archive.filter_state"), options: [] },
    {
      key: "label",
      kind: "multi",
      caseless: true,
      max: 20,
      label: t("archive.filter_labels"),
      search: true,
      placeholder: t("archive.label_search"),
      emptyText: t("components.tag_choice.no_match"),
      noneText: t("archive.no_labels"),
      options: [],
    },
    {
      key: "relation",
      kind: "choice",
      label: t("archive.filter_relation"),
      options: ["has_parent", "no_parent", "has_children"].map((value) => ({ value, label: t(`archive.relation_${value}`) })),
    },
    { key: "open_questions", kind: "choice", label: t("archive.filter_questions"), options: [{ value: "true", label: t("archive.has_questions") }] },
    { key: "pipeline", kind: "select", label: t("archive.filter_pipeline"), options: [] },
    {
      key: "stage",
      kind: "select",
      label: t("archive.filter_stage"),
      dependsOn: { key: "pipeline", except: [NO_PIPELINE] },
      load: loadStages,
      waitText: t("archive.stage_wait"),
      options: [],
    },
  ];
}

/** The orders as the bar shows them. */
export const archiveSorts = () => ARCHIVE_SORTS.map((s) => ({ value: s.value, label: s.label() }));

/** The query for `GET /api/tasks` from the query of the bar and the frame (`q`, the filters, `sort`, `limit`, `offset`): the archived cards
 * only and the order as the server names it first (as the archive always asked), then the rest. */
export function archiveQuery(query) {
  const given = new URLSearchParams(query ?? "");
  const order = ARCHIVE_SORTS.find((s) => s.value === given.get("sort")) ?? ARCHIVE_SORTS[0];
  const p = new URLSearchParams({ archived: "only", sort: order.sort, order: order.order });
  for (const [key, value] of given) if (key !== "sort" && key !== "archived" && key !== "order") p.append(key, value);
  return p;
}

/** The options of the lane filter: the board's lanes (by id: a link survives a rename) and "Lane deleted". */
export const laneOptions = (lanes) => [...lanes.map((lane) => ({ value: lane.id, label: lane.title })), { value: LANE_GONE, label: t("archive.lane_deleted") }];
/** The options of the status filter: the values of the board's state (by id). */
export const stateOptions = (states) => states.map((state) => ({ value: state.id, label: state.name }));
/** The options of the label filter: the board's labels by name (a click on a label of a row filters by its name). */
export const labelOptions = (labels) => labels.map((label) => ({ value: label.name, label: label.name }));
/** The options of the pipeline filter: "No pipeline" and the pipelines (by id). */
export const pipelineOptions = (pipelines) => [{ value: NO_PIPELINE, label: t("archive.no_pipeline") }, ...pipelines.map((p) => ({ value: p.id, label: p.name }))];
/** The options of the stage filter: the stages of the pipeline (the places of kind stage). */
export const stageOptions = (chain) => chain.filter((entry) => (entry.kind ?? "stage") === "stage").map((entry) => ({ value: entry.id, label: entry.name }));

/** Whether the page's address shows the archive (`?view=archive`). */
export const archiveInAddress = (search) => new URLSearchParams(search ?? "").get("view") === ARCHIVE_VIEW;

/** The board page's address with the archive shown (`view=archive`) or hidden (no `view`, none of the archive's names); the others stay. */
export function archiveAddress(search, on) {
  const p = new URLSearchParams(search ?? "");
  if (on) p.set("view", ARCHIVE_VIEW);
  else {
    if (p.get("view") === ARCHIVE_VIEW) p.delete("view");
    for (const key of [...p.keys()]) if (key.startsWith(ARCHIVE_PREFIX)) p.delete(key);
  }
  const text = p.toString();
  return text ? `?${text}` : "";
}

/** The orders: by the time a card came into the archive (the default, newest first) and by title. */
export const SORTS = [
  { key: "archived", label: () => t("archive.sort_newest"), compare: (a, b) => time(b) - time(a) || a.number - b.number },
  { key: "archived_asc", label: () => t("archive.sort_oldest"), compare: (a, b) => time(a) - time(b) || a.number - b.number },
  { key: "title", label: () => t("archive.sort_title"), compare: (a, b) => a.title.localeCompare(b.title) || a.number - b.number },
  { key: "title_desc", label: () => t("archive.sort_title_desc"), compare: (a, b) => b.title.localeCompare(a.title) || a.number - b.number },
];

const time = (task) => new Date(task.archived_at ?? 0).getTime();

/** What the search looks at: number, title and the first words of the text. */
export const searchText = (task) => `#${task.number} ${task.title} ${task.preview ?? task.body ?? ""}`;

/**
 * Whether an archived card stays for a typed query. `#123` is a number search: only the card with exactly that number stays, a
 * card that merely mentions "#123" in its text does not. Plain digits (`123`) are the card with that number and the cards whose TITLE contains the digits (the
 * same rule as the board search, ADR-091), never the text. Words read the number, title and text as before.
 */
export function archiveMatches(task, query) {
  const typed = String(query ?? "").trim();
  const hashed = /^#(\d+)$/.exec(typed);
  if (hashed) return task.number === Number(hashed[1]);
  if (/^\d+$/.test(typed)) return task.number === Number(typed) || String(task.title ?? "").includes(typed);
  return !typed || searchText(task).toLowerCase().includes(typed.toLowerCase());
}

/** The place of a card in the result: 0 for the card whose number is the typed digits (`272`), 1 for all others. Lower comes first. */
export function archiveRank(task, query) {
  const typed = String(query ?? "").trim();
  return /^\d+$/.test(typed) && task.number === Number(typed) ? 0 : 1;
}

/** The text of a field value as the Context tab says it (booleans in words, nothing as null). */
export function fieldText(value) {
  if (value === null || value === undefined || value === "") return null;
  if (value === true) return t("archive.yes");
  if (value === false) return t("archive.no");
  return String(value);
}

/**
 * The rows of the Context tab: the lane it was archived from, the parent and the artifact fields that are set. Pipeline,
 * stage and action are left out: an archived card is not processed.
 * @param {object} task
 * @param {{name: string, label: string}[]} fields the definitions of the artifact fields
 * @param {string|null} parentTitle
 * @returns {{label: string, value: string}[]}
 */
export function contextRows(task, fields, parentTitle) {
  const rows = [{ label: t("archive.lane"), value: task.archived_from_lane ?? t("archive.lane_gone") }];
  if (task.parent_id) rows.push({ label: t("archive.parent"), value: parentTitle ?? t("archive.parent_unknown") });
  const labelOf = new Map(fields.map((f) => [f.name, f.label ?? f.name]));
  for (const [name, value] of Object.entries(task.fields ?? {})) {
    const text = fieldText(value);
    if (text !== null) rows.push({ label: labelOf.get(name) ?? name, value: text });
  }
  return rows;
}
