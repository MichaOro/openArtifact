/* A help document of a setting as an overlay over the window (ADR-029 dialog, ADR-118 add.): the (i) of a field whose manifest names a
 * `help_doc` is a button that opens it, instead of a tooltip. One component for every field that has one; the content comes from the
 * application (graph/help_docs.py and the language files), never from this file.
 *
 *   const button = helpDocButton(setting.help_doc, { label: setting.label });   // put it after the label
 *
 * The overlay is the one `#help-modal` of the page (templates/components/help_modal.html): a native dialog, so the focus goes in, stays
 * in, Escape closes it and the focus returns to the (i) that opened it (modal.js). It is read-only and has no fields. */
import { icon } from "./icons.js";
import { Modal } from "./modal.js";
import { renderMarkdown } from "./markdown.js";
import { readDoc } from "./help-doc-model.js";
import { t } from "../i18n.js";

/** @type {Modal | null} */
let modal = null;

function helpModal() {
  const dialog = document.getElementById("help-modal");
  if (!(dialog instanceof HTMLDialogElement)) return null;
  if (!modal || modal.dialog !== dialog) modal = new Modal(dialog);
  return modal;
}
// made when the module loads: its Escape handler must stand before those of the pages (as the reader's does)
helpModal();

function make(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined) el.textContent = text;
  return el;
}

/** The sections of a document as elements: a heading and its text (limited Markdown), an example as a code block, a list of groups. */
export function drawDoc(raw) {
  const doc = readDoc(raw);
  const sections = doc.sections.map((section) => {
    const el = make("section", "help-doc__section");
    const heading = make("h3", "help-doc__heading", section.heading);
    el.append(heading);
    if (section.text.trim()) {
      const text = make("div", "help-doc__text fv-markdown");
      text.append(renderMarkdown(section.text));
      el.append(text);
    }
    if (section.example) {
      const pre = make("pre", "help-doc__example");
      pre.append(make("code", "", section.example));
      pre.tabIndex = 0; // a long example scrolls sideways: the keyboard must reach it
      pre.setAttribute("role", "region");
      pre.setAttribute("aria-label", section.heading);
      el.append(pre);
    }
    if (section.groups.length) {
      const list = make("dl", "help-doc__groups");
      for (const group of section.groups) {
        list.append(make("dt", "help-doc__group", group.label));
        const modules = make("dd", "help-doc__modules");
        modules.append(...group.modules.map((name) => make("code", "help-doc__module", name)));
        list.append(modules);
      }
      el.append(list);
    }
    return el;
  });
  return { title: doc.title, sections };
}

/**
 * Open the overlay with a document.
 * @param {unknown} raw the `help_doc` of a setting
 * @returns {boolean} whether it opened (a page without the overlay has none)
 */
export function openHelpDoc(raw) {
  const overlay = helpModal();
  if (!overlay) return false;
  const { title, sections } = drawDoc(raw);
  const heading = overlay.dialog.querySelector(".modal__title");
  const body = overlay.dialog.querySelector("[data-help-body]");
  if (!heading || !body) return false;
  heading.textContent = title || t("components.help_overlay.title");
  body.replaceChildren(...sections);
  if (!overlay.isOpen) overlay.open();
  body.scrollTop = 0;
  return true;
}

/**
 * The (i) of a field with a help document: a real button that names what it opens and opens it on click, Enter and Space.
 * @param {unknown} doc the `help_doc` of the setting
 * @param {{label: string}} options what it explains ("Code")
 * @returns {HTMLButtonElement}
 */
export function helpDocButton(doc, { label }) {
  const button = make("button", "info-tip info-tip--doc");
  button.type = "button";
  button.append(icon("info"));
  button.setAttribute("aria-label", t("components.help_overlay.open", { field: label }));
  button.setAttribute("aria-haspopup", "dialog");
  button.dataset.about = label;
  button.dataset.helpDoc = "";
  button.addEventListener("click", () => openHelpDoc(doc));
  return button;
}
