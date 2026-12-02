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

/** The file with this id in the answer of the API (a file of an execution or an upload), or null. */
export function findFile(workbench, id) {
  for (const execution of workbench?.executions ?? []) {
    const found = execution.files.find((file) => file.id === id);
    if (found) return found;
  }
  return (workbench?.uploads ?? []).find((file) => file.id === id) ?? null;
}

/** The key of the group of uploads in the choices of open and folded groups (an execution's key is its id). */
export const UPLOAD_GROUP = "upload";

/** Whether the window has no file at all: no execution wrote one and none was uploaded. */
export const isEmpty = (workbench) => (workbench?.executions?.length ?? 0) === 0 && (workbench?.uploads?.length ?? 0) === 0;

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

/** The address of a download (the server sends it as an attachment of the type text/plain). */
export const downloadUrl = (taskId, fileId) => `/api/tasks/${encodeURIComponent(taskId)}/workbench/${encodeURIComponent(fileId)}/download`;
