/* A link to one file of a card's Workbench (ADR-123, addendum "a link to a file"; ADR-077, addendum "internal links"), the part without a page.
 *
 * A link means ONE file by its id, never by its name: a file that is gone is said so, it never turns into another file that later got the name.
 * Two shapes of this instance are internal links, and nothing else:
 *
 *   /artifacts/<number or id of the card>/workbench/<file id>     the address of the application (what "Copy link" copies)
 *   /api/tasks/<id of the card>/workbench/<file id>/download      the download address, as links written before the first shape existed have it
 *
 * either root-relative or as an absolute address of this very origin, written exactly so (lower-case scheme, no user, no query, no fragment, no
 * `..`, no encoded character): an id is a UUID, a number has at most nine digits. Another origin with the same path is an ordinary link. */

const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
const NUMBER = "[1-9][0-9]{0,8}";
const APP_PATH = new RegExp(`^/artifacts/(${NUMBER}|${UUID})/workbench/(${UUID})$`);
const DOWNLOAD_PATH = new RegExp(`^/api/tasks/(${UUID})/workbench/(${UUID})/download$`);

/** Whether `ref` has the shape of a card's number or id, and `file` that of a file id (what the board accepts from its address). */
export const isWorkbenchRef = (ref, file) => new RegExp(`^(?:${NUMBER}|${UUID})$`).test(String(ref ?? "")) && new RegExp(`^${UUID}$`).test(String(file ?? ""));

/** The address of the application that opens the Workbench of the card `ref` (its number or id) on the file `file`. */
export const workbenchAddress = (ref, file) => `/artifacts/${encodeURIComponent(ref)}/workbench/${encodeURIComponent(file)}`;

/** The card and the file a root-relative path of one of the two shapes names, with the application's address of it; else null. */
function ofPath(path) {
  const match = APP_PATH.exec(path) ?? DOWNLOAD_PATH.exec(path);
  return match ? { card: match[1], file: match[2], path: workbenchAddress(match[1], match[2]) } : null;
}

/** Whether a link's address, as written, is a root-relative path of one of the two shapes (no origin is needed to tell). */
export const isWorkbenchPath = (address) => ofPath(String(address ?? "").trim()) !== null;

/**
 * The file a link's address points to when it is an internal link of this instance: `{card, file, path}` (`card` a number or an id as written,
 * `path` the application's address that opens it), else null.
 * @param {string} address the address as the text has it
 * @param {string|null|undefined} origin the origin of this instance (`location.origin`); without it only a root-relative path is internal
 */
export function workbenchTarget(address, origin) {
  const text = String(address ?? "").trim();
  if (text.startsWith("/")) return ofPath(text);
  if (!origin || !/^https?:\/\/[^/]/.test(text)) return null;
  let url;
  try {
    url = new URL(text);
  } catch {
    return null;
  }
  // exactly this origin and a path, written as the browser writes it: a user, a query, a fragment, `..`, an encoded or an upper-case letter differ
  if (url.origin !== origin || text !== `${url.origin}${url.pathname}`) return null;
  return ofPath(url.pathname);
}

/** The characters that would change the words of a link in the Markdown of the application (and in the common Markdown). */
const ACTIVE = /[\\[\]*_~`|]/g;

/** The words of a link written so that they read as they are: each character that Markdown would take as a mark gets a backslash before it. */
export const escapeLinkText = (text) => String(text ?? "").replace(ACTIVE, (char) => `\\${char}`);

/**
 * The Markdown link that "Copy link" copies: the path of the file as its words, the application's address of this instance as its address.
 * @param {{path: string, id: string}} file @param {number|string} number the card's number @param {string} origin `location.origin`
 */
export const workbenchMarkdownLink = (file, number, origin) => `[${escapeLinkText(file.path)}](${origin}${workbenchAddress(number, file.id)})`;
