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

/** The file with this id in the answer of the API, or null. */
export function findFile(workbench, id) {
  for (const execution of workbench?.executions ?? []) {
    const found = execution.files.find((file) => file.id === id);
    if (found) return found;
  }
  return null;
}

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

/** The address of a download (the server sends it as an attachment of the type text/plain). */
export const downloadUrl = (taskId, fileId) => `/api/tasks/${encodeURIComponent(taskId)}/workbench/${encodeURIComponent(fileId)}/download`;
