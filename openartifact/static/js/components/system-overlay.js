/* The ONE window for what the system reports (ADR-106 addendum 3): the executions the system ended (ADR-106, uncontrolled-section.js) and the
 * findings of the start (card #295, findings-section.js) are two sections of the same dialog, each with its own heading, count and tint, each shown
 * only when it has something unseen. With one section the window looks as before (the section's heading is hidden, the title says it).
 * It opens by itself on every page as soon as something is unseen, at a load and live (the events of the server), and closes by itself when nothing
 * unseen is left (that is not an acknowledgement).
 * What it owns once, for both sections: the delay against a click that was not meant (ARM_MS: the window can pop up under the pointer, so for the
 * first moments a deliberate button does nothing; `data-armed` shows it), the focus on the heading, the backdrop (it does nothing), and the meaning
 * of the close button and Escape: they acknowledge the executions (the rule of ADR-106 addendum 2) and NEVER the findings (a finding is
 * acknowledged on purpose; it stays and the window comes back at the next load). A window the user closed does not reopen for an acknowledgement
 * elsewhere, only for something it did not show yet.
 * ONE window per page: one dialog element, one module-level guard, one events connection, and every change (a load, an event, an acknowledgement)
 * goes through render(), which opens the same dialog or closes it. Another tab has its own page and its own window; it follows by events.
 * The decisions are in system-model.js. */
import { connectEvents } from "../tasks/events.js";
import { t } from "../i18n.js";
import { ConfirmDialog } from "./confirm-dialog.js";
import { FindingsSection } from "./findings-section.js";
import { Modal } from "./modal.js";
import { appeared, ARM_MS, closeAcknowledges, decide, freshKeys, isArmed, keyOf, layoutOf, mayShow, titleOf } from "./system-model.js";
import { UncontrolledSection } from "./uncontrolled-section.js";

let made = false;

export class SystemOverlay {
  /** @param {{modal: Modal, confirm: ConfirmDialog}} options */
  constructor({ modal, confirm }) {
    this.modal = modal;
    this.shownAt = null;
    this.timer = null;
    this.shown = new Set(); // the keys of what this page has shown
    this.visible = []; // the sections shown now
    this.dismissed = false;
    const root = modal.dialog;
    this.title = root.querySelector(".modal__title");
    // the focus lands on the heading, never on something that acknowledges when it is activated (the shared Modal focuses [data-autofocus])
    this.title.tabIndex = -1;
    this.title.setAttribute("data-autofocus", "");
    const host = { ready: () => this.#ready(), changed: () => this.render() };
    this.executions = new UncontrolledSection({ root: root.querySelector("[data-system-section='executions']"), window: host, confirm });
    this.findings = new FindingsSection({ root: root.querySelector("[data-system-section='findings']"), window: host });
    this.sections = [this.executions, this.findings];
    root.addEventListener("close", () => {
      this.#disarm();
      this.dismissed = this.#total() > 0; // closed by the user with something left (a close by render() has nothing left)
    });
    // The close button and Escape mean "I do not want to see this any more": they acknowledge what the rule says (closeAcknowledges). The backdrop is
    // not a close control: a click on it does nothing (the capture listener keeps the shared Modal from closing). Escape inside an open row menu only
    // closes that menu.
    this.source = null;
    const mark = () => {
      this.source = "close";
      window.setTimeout(() => (this.source = null), 0);
    };
    document.addEventListener(
      "keydown",
      (event) => {
        if (event.key === "Escape" && this.modal.isOpen && !event.target.closest?.(".menu")) mark();
      },
      true,
    );
    for (const button of root.querySelectorAll("[data-modal-close]")) button.addEventListener("click", mark, true);
    root.addEventListener(
      "click",
      (event) => {
        if (event.target === root) event.stopImmediatePropagation();
      },
      true,
    );
    modal.canClose = () => {
      if (this.source === "close") {
        for (const section of this.sections) if (closeAcknowledges(section.name)) section.acknowledgeOnClose();
      }
      return true;
    };
  }

  /** Ready for a deliberate action: shown long enough ago (see ARM_MS). */
  #ready() {
    return isArmed(this.shownAt, performance.now());
  }

  #arm() {
    this.shownAt = performance.now();
    const dialog = this.modal.dialog;
    delete dialog.dataset.armed;
    window.clearTimeout(this.timer);
    this.timer = window.setTimeout(() => {
      if (this.modal.isOpen) dialog.dataset.armed = "true";
    }, ARM_MS);
  }

  #disarm() {
    this.shownAt = null;
    window.clearTimeout(this.timer);
    delete this.modal.dialog.dataset.armed;
  }

  #counts() {
    return { executions: this.executions.count, findings: this.findings.count };
  }

  #total() {
    return layoutOf(this.#counts()).total;
  }

  /** Read both lists from the server and open or close the window by what is unseen: one render, so one window and one opening. */
  async load() {
    await Promise.all(this.sections.map((section) => section.load()));
    this.render();
  }

  /** The events of the page: new endings, acknowledgements in other tabs. */
  onEvent(type, data) {
    for (const section of this.sections) section.onEvent(type, data);
  }

  /** The one place that shows, updates, opens or closes the window. */
  render() {
    const counts = this.#counts();
    const layout = layoutOf(counts);
    const keys = this.sections.flatMap((section) => section.items.map((item) => keyOf(section.name, item.id)));
    const action = decide({ total: layout.total, isOpen: this.modal.isOpen, dismissed: this.dismissed, fresh: freshKeys(this.shown, keys).length });
    if (action === "stay" && !this.modal.isOpen) return; // closed by the user: nothing new to show
    if (action === "close") {
      this.modal.close();
      return;
    }
    const title = titleOf(counts);
    this.title.textContent = t(title.key, { count: title.count });
    const dialog = this.modal.dialog;
    dialog.dataset.single = String(layout.single);
    for (const section of this.sections) {
      section.root.hidden = !layout.sections.includes(section.name);
      if (!section.root.hidden) section.render();
    }
    for (const key of keys) this.shown.add(key);
    if (this.modal.isOpen && appeared(this.visible, layout.sections)) this.#arm();
    this.visible = layout.sections;
    if (action === "open") {
      this.dismissed = false;
      this.#arm();
      this.modal.open();
    }
  }
}

/** Start the window of this page (once): it needs the markup of base.html and does nothing on the sign-in page. */
export function startSystemOverlay() {
  if (made || !mayShow(window.location.pathname)) return null;
  const dialog = document.getElementById("system-modal");
  const confirm = document.getElementById("uncontrolled-confirm-modal");
  if (!dialog || !confirm) return null;
  made = true;
  const overlay = new SystemOverlay({ modal: new Modal(dialog), confirm: new ConfirmDialog(new Modal(confirm)) });
  connectEvents({ onEvent: (type, data) => overlay.onEvent(type, data), onOpen: () => overlay.load(), onClosed: () => {} });
  return overlay;
}

startSystemOverlay();
