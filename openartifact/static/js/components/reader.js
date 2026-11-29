/* The reader (ADR-096): the whole text of a block that scrolls in its room, in the one window every page has (`#reader-modal`, templates/components/reader_modal.html),
 * sized like the artifact dialog and stretched up to the screen edge (css/modal.css `data-dialog-size="reader"`; the proportions live there, not here).
 *
 *   openReader({ source: block, text: () => string, title?: string, attachCopy });
 *
 * What the window shows is what the block shows: a field is shown as its value (as written, line breaks kept), any other block as a copy of
 * itself, so a rendered Markdown body stays rendered and a pre stays a pre. The copy button stays in the window (it copies the whole text);
 * the expand control does not (`expand: false`): a text that is already shown as large as the window allows is not expanded again.
 * The focus goes back to the control that opened the window (the native dialog restores it). */
import { Modal } from "./modal.js";
import { t } from "../i18n.js";

/** @type {Modal | null} */
let modal = null;

/** The window of this page, or null where the page has none (a page without the base template). */
function readerModal() {
  const dialog = document.getElementById("reader-modal");
  if (!(dialog instanceof HTMLDialogElement)) return null;
  if (!modal || modal.dialog !== dialog) modal = new Modal(dialog);
  return modal;
}

// Made when the module loads, not at the first use: its Escape handler (modal.js) must stand before those of the pages, which look at `defaultPrevented` to leave an
// Escape that closed a window alone (a flow page deselects its step on Escape: it must not, while the reader is closed with it).
readerModal();

/** Whether a reader window exists on this page: the expand control is only offered where it can open. */
export function hasReader() {
  return document.getElementById("reader-modal") instanceof HTMLDialogElement;
}

/** What the window shows for `source`: its value as a `pre` for a field, else a copy of the block without ids and without the copy button's classes. */
export function readerContent(source, text) {
  if ("value" in source) {
    const pre = document.createElement("pre");
    pre.className = "reader__content reader__content--text";
    pre.textContent = text();
    return pre;
  }
  const copy = source.cloneNode(true);
  copy.classList.add("reader__content");
  copy.classList.remove("has-copy", "has-expand", "copy-host");
  copy.removeAttribute("id");
  copy.querySelectorAll("[id]").forEach((node) => node.removeAttribute("id")); // a copy must not repeat an id of the page
  return copy;
}

/**
 * Open the window with the whole text of `source`.
 * @param {{source: HTMLElement, text: () => string, title?: string, attachCopy: Function}} options
 *   `attachCopy` is given by the copy button (it would be a cycle to import it here)
 * @returns {boolean} whether the window opened
 */
export function openReader({ source, text, title = t("components.reader.title"), attachCopy }) {
  const reader = readerModal();
  if (!reader) return false;
  const body = reader.dialog.querySelector("[data-reader-body]");
  const heading = reader.dialog.querySelector(".modal__title");
  if (!body || !heading) return false;
  heading.textContent = title;
  const content = readerContent(source, text);
  body.replaceChildren(content);
  attachCopy(content, text, { always: true, expand: false });
  if (!reader.isOpen) reader.open();
  body.scrollTop = 0;
  return true;
}
