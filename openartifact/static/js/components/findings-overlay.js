/* The window for what the start found that is wrong or weak (card #295): an unknown setting name (with "did you mean"), a weak security setting, a
 * directory that cannot be reached. It opens by itself on every page of the application as soon as a finding was not acknowledged, at a load and
 * in step with the other tabs (the event `startup_findings.acknowledged`), and lists them as long rows (the bordered rows of the window of ADR-106):
 * the headline with a chip for the severity, the explanation and the day of the first sighting.
 * INFORMATION ONLY: nothing here is opened, rerun or chosen; the cause is a matter for the configuration and the host. A row has one control, its
 * own "Acknowledge" button (no menu, no selection, the row itself is not a button), and the footer has "Acknowledge all". The close button and
 * Escape acknowledge all that are listed, as in the window of ADR-106 (addendum 2); the backdrop, the texts, a reload and focus changes do not. The
 * focus lands on the heading, and for the first moments (ARM_MS) the window ignores a click on its buttons: it can pop up under the pointer.
 * An acknowledgement is stored on the server and the finding does not come back unless it changes (its fingerprint).
 * What is shared with the window of ADR-106 is used, not copied: the delay and the pages (uncontrolled-model.js through findings-model.js), the shared
 * Modal, the card body of the long row, the chip, the events connection, the request helper and the styles of that window. Its own class stays
 * untouched; folding both onto one base class is a refactor of that window and not part of this card.
 * One per page (a module-level guard). The decisions are in findings-model.js. */
import { connectEvents } from "../tasks/events.js";
import { formatDateTime } from "../tasks/history-format.js";
import { request } from "../http.js";
import { t } from "../i18n.js";
import { icon } from "./icons.js";
import { cardBody, chip, make } from "./management-page.js";
import { Modal } from "./modal.js";
import { ARM_MS, describe, isArmed, mayShow, rowOf, shouldBeOpen, unseenOf, without } from "./findings-model.js";

const LIST = "/api/startup-findings?acknowledged=false";
const ACKNOWLEDGE = "/api/startup-findings/acknowledge";
let made = false;

export class FindingsOverlay {
  /** @param {{modal: Modal}} options */
  constructor({ modal }) {
    this.modal = modal;
    this.findings = [];
    this.busy = false;
    this.shownAt = null;
    this.timer = null;
    const root = modal.dialog;
    this.title = root.querySelector(".modal__title");
    // the focus lands on the heading, never on a button (the shared Modal focuses [data-autofocus])
    this.title.tabIndex = -1;
    this.title.setAttribute("data-autofocus", "");
    root.addEventListener("close", () => this.#disarm());
    // The close button and Escape mean "I do not want to see this any more": they acknowledge all that are listed. The backdrop is not a close control.
    this.source = null;
    const mark = () => {
      this.source = "close";
      window.setTimeout(() => (this.source = null), 0);
    };
    document.addEventListener(
      "keydown",
      (event) => {
        if (event.key === "Escape" && this.modal.isOpen) mark();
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
      if (this.source === "close") this.#acknowledge(null);
      return true;
    };
    this.list = root.querySelector("[data-findings-list]");
    this.error = root.querySelector("[data-findings-error]");
    this.ackAll = root.querySelector("[data-findings-ack-all]");
    this.ackAll.addEventListener("click", () => this.#ready() && this.#acknowledge(null));
  }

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

  /** Read the unseen findings from the server and open or close the window by them. */
  async load() {
    try {
      this.findings = unseenOf(await request(LIST));
    } catch {
      return; // not signed in or the server is away: nothing to report here
    }
    this.#render();
  }

  /** The events of the page: an acknowledgement in another tab. */
  onEvent(type, data) {
    if (type === "startup_findings.acknowledged") {
      this.findings = without(this.findings, data.ids);
      this.#render();
    }
  }

  #render() {
    this.error.hidden = true;
    if (!shouldBeOpen(this.findings)) {
      if (this.modal.isOpen) this.modal.close();
      return;
    }
    this.title.textContent = t("findings.title", { count: this.findings.length });
    this.list.replaceChildren(...this.findings.map((finding) => this.#row(finding)));
    this.ackAll.disabled = this.busy;
    if (!this.modal.isOpen) {
      this.#arm();
      this.modal.open();
    }
  }

  #row(finding) {
    const row = rowOf(finding);
    const words = describe(finding);
    const headline = t(`findings.headline_${words.headline.name}`, words.headline.params);
    const detail = words.detail ? t(`findings.detail_${words.detail.name}`, words.detail.params) : row.message;
    const item = make("li", "long-row glass long-row--bordered findings__row");
    item.dataset.finding = row.id;
    item.dataset.severity = row.severity;
    const text = make("span", "findings__detail", detail);
    text.title = row.message;
    const body = make("div", "long-row__open findings__body");
    body.append(
      cardBody({
        title: headline,
        chips: [chip(t(`findings.severity_${row.severity}`))],
        facts: [text],
        date: row.seenAt ? formatDateTime(row.seenAt) : null,
      }),
    );
    item.append(body);
    const label = t("findings.acknowledge_one", { headline });
    const button = make("button", "icon-button icon-button--sm long-row__menu findings__ack");
    button.type = "button";
    button.title = label;
    button.setAttribute("aria-label", label);
    button.dataset.findingAck = row.id;
    button.append(icon("check"));
    button.addEventListener("click", () => this.#ready() && this.#acknowledge([row.id]));
    item.append(button);
    return item;
  }

  /** Acknowledge these (or all) on the server; the list follows at once for this tab, the event brings the others along. */
  async #acknowledge(ids) {
    this.busy = true;
    try {
      await request(ACKNOWLEDGE, { method: "POST", body: JSON.stringify(ids ? { ids } : { all: true }) });
      this.findings = ids ? without(this.findings, ids) : [];
      this.#render();
    } catch (error) {
      this.#fail(error.message);
    } finally {
      this.busy = false;
    }
  }

  #fail(message) {
    this.error.textContent = message;
    this.error.hidden = false;
  }
}

/** Start the window of this page (once): it needs the markup of base.html and does nothing on the sign-in page. */
export function startFindingsOverlay() {
  if (made || !mayShow(window.location.pathname)) return null;
  const dialog = document.getElementById("findings-modal");
  if (!dialog) return null;
  made = true;
  const overlay = new FindingsOverlay({ modal: new Modal(dialog) });
  connectEvents({ onEvent: (type, data) => overlay.onEvent(type, data), onOpen: () => overlay.load(), onClosed: () => {} });
  return overlay;
}

startFindingsOverlay();
