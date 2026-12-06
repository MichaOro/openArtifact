/* The Workbench files of a card that is being created, without the DOM. They are chosen in the create dialog and stay in the browser's memory, with the
 * limits of the upload to a saved card (ADR-123, addendum), until the card exists; only then are they sent to it, one after the other. Nothing reaches
 * the server before. Closing the dialog drops them. Pure: tests/js/workbench-draft-model.test.mjs. */
import { UPLOAD_CLIENT_MAX } from "./workbench-model.js";

/** The limits of the server when the settings cannot be read (the defaults of `workbench_max_*`). */
export const DEFAULT_LIMITS = { maxFiles: 50, maxFileBytes: 1024 * 1024, maxTotalBytes: 5 * 1024 * 1024 };

/** The limits as the dialog counts them (in bytes) from `GET /api/settings/run-limits` (`workbench_max_files`, `workbench_max_file_kib`, `workbench_max_total_kib`). */
export function limitsOf(runLimits) {
  if (!runLimits) return { ...DEFAULT_LIMITS };
  return {
    maxFiles: runLimits.workbench_max_files ?? DEFAULT_LIMITS.maxFiles,
    maxFileBytes: (runLimits.workbench_max_file_kib ?? DEFAULT_LIMITS.maxFileBytes / 1024) * 1024,
    maxTotalBytes: (runLimits.workbench_max_total_kib ?? DEFAULT_LIMITS.maxTotalBytes / 1024) * 1024,
  };
}

/** The files and the bytes of a list together. */
export const totalsOf = (files) => ({ files: files.length, bytes: files.reduce((sum, file) => sum + file.bytes.length, 0) });

/** Whether the bytes are a text the server takes: valid UTF-8 without a NUL (the server judges the content, not the ending of the name). */
function isText(bytes) {
  if (!(bytes instanceof Uint8Array)) return true; // only the size was asked for
  if (bytes.includes(0)) return false;
  try {
    new TextDecoder("utf-8", { fatal: true }).decode(bytes);
    return true;
  } catch {
    return false;
  }
}

/**
 * Add a file to the list, or say why it cannot be added. The list is never changed: a new one is returned with the refusal (`problem`, or `null`).
 * A refusal is `{code, name, ...}`: `empty_name`, `name_taken` (case does not tell names apart), `too_large` (`size`, `max`), `binary`, `too_many` (`max`),
 * `total_too_large` (`max`). The name is checked again by the server when the file is sent, so a name the rules of a path refuse fails then.
 * @param {{name: string, bytes: Uint8Array}[]} files
 * @param {{name: string, bytes: Uint8Array}} candidate
 * @param {{maxFiles: number, maxFileBytes: number, maxTotalBytes: number}} limits
 */
export function addFile(files, candidate, limits) {
  const name = String(candidate.name ?? "").trim();
  const refuse = (problem) => ({ files, problem: { ...problem, name } });
  if (!name) return refuse({ code: "empty_name" });
  if (files.some((file) => file.name.toLowerCase() === name.toLowerCase())) return refuse({ code: "name_taken" });
  const size = candidate.bytes.length;
  const most = Math.min(limits.maxFileBytes, UPLOAD_CLIENT_MAX);
  if (size > most) return refuse({ code: "too_large", size, max: most });
  if (!isText(candidate.bytes)) return refuse({ code: "binary" });
  if (files.length >= limits.maxFiles) return refuse({ code: "too_many", max: limits.maxFiles });
  if (totalsOf(files).bytes + size > limits.maxTotalBytes) return refuse({ code: "total_too_large", max: limits.maxTotalBytes });
  return { files: [...files, { name, bytes: candidate.bytes }], problem: null };
}

/** The list without the file of this name. */
export const removeFile = (files, name) => files.filter((file) => file.name !== name);

/**
 * Send the files one after the other, in order; a file that fails is listed and the rest still go (the card exists, so nothing is rolled back).
 * @param {{name: string, bytes: Uint8Array}[]} files
 * @param {(file: {name: string, bytes: Uint8Array}) => Promise<unknown>} send
 * @returns {Promise<{name: string, reason: string}[]>} the files that were not taken, each with the server's reason
 */
export async function uploadAll(files, send) {
  const failed = [];
  for (const file of files) {
    try {
      await send(file);
    } catch (problem) {
      failed.push({ name: file.name, reason: problem?.detail ?? problem?.message ?? "" });
    }
  }
  return failed;
}
