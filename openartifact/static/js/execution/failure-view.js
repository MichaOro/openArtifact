/* The whole text of an error in the reader window every page has (components/reader.js): the title says whose error it is, the copy button copies the
 * whole text, Escape closes it, and the caller says where the focus goes back to. The text is shown as it is (text content, never markup). */
import { attachCopy } from "../components/copy-button.js";
import { openReader } from "../components/reader.js";

/**
 * @param {{title: string, text: string, onClosed?: () => void}} options
 * @returns {boolean} whether the window opened
 */
export function showFailure({ title, text, onClosed = null }) {
  const source = document.createElement("textarea"); // the reader shows a field as its value, line breaks kept
  source.value = text;
  const opened = openReader({ source, text: () => text, title, attachCopy });
  if (opened && onClosed) document.getElementById("reader-modal")?.addEventListener("close", () => window.requestAnimationFrame(onClosed), { once: true });
  return opened;
}
