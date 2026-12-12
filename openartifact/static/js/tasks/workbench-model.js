/* The Workbench of a card (card #241, ADR-123), the part without a page: the files of one execution as folders and files, and sizes in words. */

/**
 * The files of one execution as a tree: folders first, then files, each by name (case does not matter, numbers count as numbers, so `a-2.txt` comes before `a-10.txt`).
 * @param {{path: string}[]} files
 * @returns {({kind: "folder", name: string, path: string, children: any[]} | {kind: "file", name: string, file: object})[]}
 */
export function treeOf(files) {
  const root = [];
  for (const file of files) {
    const parts = file.path.split("/");
    let level = root;
    parts.slice(0, -1).forEach((name, index) => {
      const path = parts.slice(0, index + 1).join("/");
      let folder = level.find((entry) => entry.kind === "folder" && entry.name === name);
      if (!folder) {
        folder = { kind: "folder", name, path, children: [] };
        level.push(folder);
      }
      level = folder.children;
    });
    level.push({ kind: "file", name: parts.at(-1), file });
  }
  return sorted(root);
}

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });

function sorted(level) {
  level.sort((a, b) => (a.kind === b.kind ? collator.compare(a.name, b.name) : a.kind === "folder" ? -1 : 1));
  for (const entry of level) if (entry.kind === "folder") sorted(entry.children);
  return level;
}

/**
 * The same tree as the flat rows of a table, in the order they are read: a folder row (its name, its depth) and below it its entries, one level deeper.
 * @returns {({kind: "folder", name: string, path: string, depth: number} | {kind: "file", name: string, depth: number, file: object})[]}
 */
export function rowsOf(files) {
  const rows = [];
  const walk = (level, depth) => {
    for (const entry of level) {
      if (entry.kind === "folder") {
        rows.push({ kind: "folder", name: entry.name, path: entry.path, depth });
        walk(entry.children, depth + 1);
      } else rows.push({ kind: "file", name: entry.name, depth, file: entry.file });
    }
  };
  walk(treeOf(files), 0);
  return rows;
}

/** A size in bytes in words: "11 B", "1.5 KiB", "2.0 MiB". */
export function sizeText(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;
}

/** The file with this id in the answer of the API (a file of an execution, an upload or a persisted file), or null. */
export function findFile(workbench, id) {
  for (const execution of workbench?.executions ?? []) {
    const found = execution.files.find((file) => file.id === id);
    if (found) return found;
  }
  return [...(workbench?.uploads ?? []), ...(workbench?.persisted ?? [])].find((file) => file.id === id) ?? null;
}

/** The key of the group the file with this id is in (an execution's id, `UPLOAD_GROUP` or `PERSISTED_GROUP`), or null when no group has it. */
export function groupOf(workbench, id) {
  const execution = (workbench?.executions ?? []).find((entry) => entry.files.some((file) => file.id === id));
  if (execution) return execution.execution_id;
  if ((workbench?.uploads ?? []).some((file) => file.id === id)) return UPLOAD_GROUP;
  if ((workbench?.persisted ?? []).some((file) => file.id === id)) return PERSISTED_GROUP;
  return null;
}

/** The key of the group of uploads in the choices of open and folded groups (an execution's key is its id). */
export const UPLOAD_GROUP = "upload";
/** The key of the group of persisted files (card #631). */
export const PERSISTED_GROUP = "persisted";

/** Whether the window has no file at all: no execution wrote one, none was uploaded and none was persisted. */
export const isEmpty = (workbench) =>
  (workbench?.executions?.length ?? 0) === 0 && (workbench?.uploads?.length ?? 0) === 0 && (workbench?.persisted?.length ?? 0) === 0;

/** The largest file the window sends at all (10 MiB, the largest value of the setting): a bigger one is refused here and not read into memory. */
export const UPLOAD_CLIENT_MAX = 10 * 1024 * 1024;

/** Bytes as base64 text (what the upload route takes), built in pieces so a large file does not overflow the call stack. */
export function toBase64(bytes) {
  const piece = 0x8000;
  let text = "";
  for (let at = 0; at < bytes.length; at += piece) text += String.fromCharCode(...bytes.subarray(at, at + piece));
  return btoa(text);
}

/** The body of an upload request for one file under a name. @param {Uint8Array} bytes */
export const uploadBody = (name, bytes) => JSON.stringify({ name, content_base64: toBase64(bytes) });

/** The address of the list of a card's Workbench (metadata only). */
export const workbenchUrl = (taskId) => `/api/tasks/${encodeURIComponent(taskId)}/workbench`;
export const uploadUrl = (taskId) => `/api/tasks/${encodeURIComponent(taskId)}/workbench/upload`;
export const removeUrl = (taskId, fileId) => `/api/tasks/${encodeURIComponent(taskId)}/workbench/${encodeURIComponent(fileId)}`;

/**
 * What the dialog to rename starts with after a refused upload: the free name the server offered, else the name that was refused.
 * @param {{body?: {suggestion?: unknown}}} problem the refusal (an ApiError)
 */
export function nameToOffer(problem, name) {
  const suggestion = problem?.body?.suggestion;
  return typeof suggestion === "string" && suggestion ? suggestion : name;
}

/** Whether a refusal says that the name is taken (the window then asks for another name instead of showing an error). */
export const isNameTaken = (problem) => problem?.status === 409 && problem?.code === "name_taken";

/** What a group row says of one execution: how many files it wrote and their bytes together. */
export function summaryOf(execution) {
  return { files: execution.files.length, bytes: execution.files.reduce((sum, file) => sum + file.size, 0) };
}

/** The counts of the footer: executions, files and bytes over everything the window lists. */
export function totalsOf(workbench) {
  return { executions: workbench?.executions?.length ?? 0, files: workbench?.files ?? 0, bytes: workbench?.bytes ?? 0 };
}

/**
 * Whether the group of an execution is open: what the user chose (`choices`, execution id to true or false) wins; without a choice only the newest
 * execution (index 0, the API sends the newest first) is open.
 * @param {Map<string, boolean>} choices
 */
export const isExpanded = (choices, execution, index) => choices.get(execution.execution_id) ?? index === 0;

/** Whether the group of uploads is open: open unless the user folded it. */
export const uploadsExpanded = (choices) => choices.get(UPLOAD_GROUP) ?? true;

/** Whether the group of persisted files is open: open unless the user folded it. */
export const persistedExpanded = (choices) => choices.get(PERSISTED_GROUP) ?? true;

// ── persisting a file of a run (card #631, ADR-179) ──────────────────

/** The states of an execution that has not ended: its files cannot be persisted yet (a node of it may still change them). */
const UNFINISHED = new Set(["queued", "waiting", "running"]);

/** Whether the files of this execution can be persisted: only when it has ended. */
export const canPersist = (execution) => Boolean(execution?.status) && !UNFINISHED.has(execution.status);

/** The places of the actions at the right of a file's row, left to right (one flexible icon list: only the active ones are drawn, no gaps). "Copy link"
 * (card #578) is the first: the list grows to the left from its right anchor, so the actions that were there keep their places on the screen. */
export const FILE_ORDER = { link: 5, download: 10, persist: 20, remove: 30 };

/**
 * The actions a file's row shows, by the group it is in: every file has its link copied and downloads; a file of an execution that has ended can be
 * persisted; a file the user uploaded or persisted can be removed.
 * @param {{kind: "execution", status: string} | {kind: "upload"} | {kind: "persisted"}} group
 * @returns {string[]} keys of FILE_ORDER, left to right
 */
export function fileActions(group) {
  const on = { link: true, download: true, persist: group?.kind === "execution" && canPersist(group), remove: group?.kind === "upload" || group?.kind === "persisted" };
  return Object.keys(FILE_ORDER)
    .filter((key) => on[key])
    .sort((a, b) => FILE_ORDER[a] - FILE_ORDER[b]);
}

export const persistUrl = (taskId, fileId) => `/api/tasks/${encodeURIComponent(taskId)}/workbench/${encodeURIComponent(fileId)}/persist`;
export const persistExecutionUrl = (taskId, executionId) =>
  `/api/tasks/${encodeURIComponent(taskId)}/workbench/executions/${encodeURIComponent(executionId)}/persist`;

/**
 * Where a persisted file came from, for the line under its name: the number of the execution that wrote it, the node and when it was persisted.
 * `key` is the i18n key of the line: with the number (`workbench.origin`), or only the time when the number is not known (`workbench.origin_when`).
 * @param {{execution_number?: number|null, node?: string, persisted?: string}} file
 */
export function originOf(file) {
  const number = Number.isInteger(file?.execution_number) ? file.execution_number : null;
  return { key: number === null ? "workbench.origin_when" : "workbench.origin", number, node: file?.node ?? "", when: file?.persisted ?? null };
}

/** The address of a download (the server sends it as an attachment of the type text/plain). */
export const downloadUrl = (taskId, fileId) => `/api/tasks/${encodeURIComponent(taskId)}/workbench/${encodeURIComponent(fileId)}/download`;
